#!/usr/bin/env python3
"""Prune old untagged GHCR container package versions safely.

Retains all tagged versions, all versions newer than the configured cut-off,
at least `keep_n_most_recent` total versions, and every child digest referenced
by kept multi-arch OCI/Docker image indices (including attestation manifests).
"""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
import re
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

GITHUB_API_VERSION = "2022-11-28"
USER_AGENT = "misraaks-github-workflows-ghcr-cleanup"
MANIFEST_ACCEPT_HEADER = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
DURATION_RE = re.compile(r"^\s*(\d+(?:\.0+)?)\s*([dhm])?\s*$", re.IGNORECASE)
LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')


class ProtectionError(RuntimeError):
    """Raised when kept manifests cannot be safely inspected."""


@dataclass(frozen=True)
class PackageVersion:
    version_id: int
    name: str
    tags: tuple[str, ...]
    created_at: datetime

    @property
    def is_tagged(self) -> bool:
        return len(self.tags) > 0


@dataclass(frozen=True)
class RetentionPlan:
    keep: tuple[PackageVersion, ...]
    candidates: tuple[PackageVersion, ...]


@dataclass(frozen=True)
class CleanupResult:
    package: str
    total: int
    candidates: int
    protected: int
    deleted: int
    failed: int
    remaining: int
    dry_run: bool
    aborted_reason: str | None = None


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


def parse_cut_off(raw: str) -> timedelta:
    """Parse durations like '14d', '24h', '30m', or plain integer days ('14')."""
    match = DURATION_RE.match(raw)
    if not match:
        raise ValueError(
            f"Invalid cut-off '{raw}'. Expected non-negative duration like '14d', '24h', '30m', or integer days."
        )
    amount = int(float(match.group(1)))
    unit = (match.group(2) or "d").lower()
    if unit == "d":
        return timedelta(days=amount)
    if unit == "h":
        return timedelta(hours=amount)
    return timedelta(minutes=amount)


def parse_non_negative_int(raw: str, name: str) -> int:
    cleaned = raw.strip()
    if re.fullmatch(r"\d+(?:\.0+)?", cleaned):
        return int(float(cleaned))
    raise ValueError(f"Invalid {name} '{raw}'. Expected a non-negative integer.")


def parse_bool(raw: str, name: str) -> bool:
    cleaned = raw.strip().lower()
    if cleaned in {"true", "1", "yes"}:
        return True
    if cleaned in {"false", "0", "no", ""}:
        return False
    raise ValueError(f"Invalid {name} '{raw}'. Expected 'true' or 'false'.")


def parse_timestamp(raw: str) -> datetime:
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_next_link(link_header: str | None) -> str | None:
    if not link_header:
        return None
    match = LINK_NEXT_RE.search(link_header)
    return match.group(1) if match else None


def parse_version(raw: dict[str, Any]) -> PackageVersion:
    tags_raw = ((raw.get("metadata") or {}).get("container") or {}).get("tags") or []
    tags = tuple(str(tag) for tag in tags_raw if tag)
    ts_raw = raw.get("created_at") or raw.get("updated_at")
    if not ts_raw:
        raise ValueError(f"Package version {raw.get('id')} is missing created_at/updated_at.")
    return PackageVersion(
        version_id=int(raw["id"]),
        name=str(raw.get("name") or ""),
        tags=tags,
        created_at=parse_timestamp(str(ts_raw)),
    )


def plan_retention(
    versions: list[PackageVersion],
    *,
    now: datetime,
    cut_off: timedelta,
    keep_n_most_recent: int,
) -> RetentionPlan:
    """Partition versions into kept versions and old untagged deletion candidates."""
    ordered = sorted(versions, key=lambda v: (v.created_at, v.version_id), reverse=True)
    if len(ordered) <= keep_n_most_recent:
        return RetentionPlan(keep=tuple(ordered), candidates=())

    cutoff_time = now - cut_off
    always_keep: list[PackageVersion] = []
    old_untagged: list[PackageVersion] = []

    for version in ordered:
        if version.is_tagged or version.created_at >= cutoff_time:
            always_keep.append(version)
        else:
            old_untagged.append(version)

    extra_keep = max(keep_n_most_recent - len(always_keep), 0)
    keep = tuple(always_keep + old_untagged[:extra_keep])
    candidates = tuple(old_untagged[extra_keep:])
    return RetentionPlan(keep=keep, candidates=candidates)


def default_http_request(
    method: str,
    url: str,
    headers: dict[str, str],
    timeout: float = 30.0,
) -> HttpResponse:
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return HttpResponse(status=resp.status, headers=resp_headers, body=resp.read())
    except urllib.error.HTTPError as err:
        resp_headers = {k.lower(): v for k, v in err.headers.items()} if err.headers else {}
        body = err.read() if err.fp else b""
        return HttpResponse(status=err.code, headers=resp_headers, body=body)


def request_with_retry(
    request_fn: Callable[[str, str, dict[str, str]], HttpResponse],
    method: str,
    url: str,
    headers: dict[str, str],
    *,
    max_retries: int = 2,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> HttpResponse:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = request_fn(method, url, headers)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt == max_retries:
                raise
            sleep_fn(float(attempt + 1))
            continue

        if resp.status in TRANSIENT_HTTP_CODES and attempt < max_retries:
            retry_after_raw = resp.headers.get("retry-after", "")
            delay = float(attempt + 1)
            if retry_after_raw.isdigit():
                delay = min(float(int(retry_after_raw)), 10.0)
            sleep_fn(delay)
            continue
        return resp
    raise RuntimeError(f"Request failed for {method} {url}: {last_exc}")


class GitHubPackagesClient:
    def __init__(
        self,
        *,
        token: str,
        api_url: str = "https://api.github.com",
        request_fn: Callable[[str, str, dict[str, str]], HttpResponse] = default_http_request,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._request_fn = request_fn
        self._sleep_fn = sleep_fn
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": USER_AGENT,
        }

    def get_owner_type(self, repo_full: str) -> str:
        url = f"{self._api_url}/repos/{repo_full}"
        resp = request_with_retry(self._request_fn, "GET", url, self._headers, sleep_fn=self._sleep_fn)
        if resp.status != 200:
            raise RuntimeError(
                f"Failed to fetch repository metadata for '{repo_full}' (HTTP {resp.status}): {_error_snippet(resp.body)}"
            )
        owner_type = (resp.json().get("owner") or {}).get("type")
        if not owner_type:
            raise RuntimeError(f"Repository metadata for '{repo_full}' did not include owner.type.")
        return str(owner_type)

    def versions_base_url(self, *, owner: str, owner_type: str, package: str) -> str:
        prefix = "orgs" if owner_type == "Organization" else "users"
        encoded_owner = urllib.parse.quote(owner, safe="")
        encoded_package = urllib.parse.quote(package, safe="")
        return f"{self._api_url}/{prefix}/{encoded_owner}/packages/container/{encoded_package}/versions"

    def list_versions(self, *, owner: str, owner_type: str, package: str) -> list[PackageVersion] | None:
        base_url = self.versions_base_url(owner=owner, owner_type=owner_type, package=package)
        next_url: str | None = f"{base_url}?per_page=100"
        versions: list[PackageVersion] = []

        while next_url:
            resp = request_with_retry(self._request_fn, "GET", next_url, self._headers, sleep_fn=self._sleep_fn)
            if resp.status == 404 and not versions:
                return None
            if resp.status != 200:
                raise RuntimeError(
                    f"Failed to list versions for '{package}' (HTTP {resp.status}): {_error_snippet(resp.body)}"
                )
            payload = resp.json()
            if not isinstance(payload, list):
                raise RuntimeError(f"Unexpected non-list response listing versions for '{package}'.")
            versions.extend(parse_version(item) for item in payload)
            next_url = parse_next_link(resp.headers.get("link"))

        return versions

    def delete_version(
        self,
        *,
        owner: str,
        owner_type: str,
        package: str,
        version_id: int,
    ) -> tuple[bool, str | None]:
        base_url = self.versions_base_url(owner=owner, owner_type=owner_type, package=package)
        url = f"{base_url}/{version_id}"
        resp = request_with_retry(self._request_fn, "DELETE", url, self._headers, sleep_fn=self._sleep_fn)
        if resp.status in {200, 204, 404}:
            return True, None
        return False, f"HTTP {resp.status}: {_error_snippet(resp.body)}"


class GhcrRegistryClient:
    def __init__(
        self,
        *,
        actor: str,
        token: str,
        registry_url: str = "https://ghcr.io",
        request_fn: Callable[[str, str, dict[str, str]], HttpResponse] = default_http_request,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._actor = actor or "x-access-token"
        self._token = token
        self._registry_url = registry_url.rstrip("/")
        self._request_fn = request_fn
        self._sleep_fn = sleep_fn

    def get_pull_token(self, repository: str) -> str:
        scope = urllib.parse.quote(f"repository:{repository}:pull", safe="")
        url = f"{self._registry_url}/token?service=ghcr.io&scope={scope}"
        basic = base64.b64encode(f"{self._actor}:{self._token}".encode("utf-8")).decode("ascii")
        headers = {
            "Authorization": f"Basic {basic}",
            "User-Agent": USER_AGENT,
        }
        try:
            resp = request_with_retry(self._request_fn, "GET", url, headers, sleep_fn=self._sleep_fn)
        except Exception as exc:
            raise ProtectionError(f"Failed to obtain GHCR pull token: {exc}") from exc

        if resp.status != 200:
            raise ProtectionError(
                f"Failed to obtain GHCR pull token (HTTP {resp.status}): {_error_snippet(resp.body)}"
            )
        try:
            bearer = str(resp.json().get("token") or "")
        except ValueError as exc:
            raise ProtectionError(f"Invalid JSON in GHCR token response: {exc}") from exc
        if not bearer:
            raise ProtectionError("GHCR token response did not contain a pull token.")
        return bearer

    def get_manifest_children(self, repository: str, digest: str, bearer_token: str) -> list[str]:
        url = f"{self._registry_url}/v2/{repository}/manifests/{digest}"
        headers = {
            "Authorization": f"Bearer {bearer_token}",
            "Accept": MANIFEST_ACCEPT_HEADER,
            "User-Agent": USER_AGENT,
        }
        try:
            resp = request_with_retry(self._request_fn, "GET", url, headers, sleep_fn=self._sleep_fn)
        except Exception as exc:
            raise ProtectionError(f"Failed to inspect manifest {digest}: {exc}") from exc

        if resp.status == 404:
            return []
        if resp.status != 200:
            raise ProtectionError(
                f"Unexpected HTTP {resp.status} inspecting manifest {digest}: {_error_snippet(resp.body)}"
            )
        try:
            manifest = resp.json()
        except ValueError as exc:
            raise ProtectionError(f"Invalid JSON inspecting manifest {digest}: {exc}") from exc

        children: list[str] = []
        for entry in manifest.get("manifests") or []:
            child_digest = entry.get("digest") if isinstance(entry, dict) else None
            if isinstance(child_digest, str) and child_digest.startswith("sha256:"):
                children.append(child_digest)
        return children


def collect_protected_digests(
    kept_versions: tuple[PackageVersion, ...],
    *,
    repository: str,
    registry: GhcrRegistryClient,
) -> set[str]:
    """Walk kept OCI/Docker manifests via BFS to protect all referenced child digests."""
    seed_digests = sorted({v.name for v in kept_versions if v.name.startswith("sha256:")})
    if not seed_digests:
        return set()

    bearer_token = registry.get_pull_token(repository)
    queue: deque[str] = deque(seed_digests)
    visited: set[str] = set()
    protected: set[str] = set()

    while queue:
        digest = queue.popleft()
        if digest in visited:
            continue
        visited.add(digest)

        for child_digest in registry.get_manifest_children(repository, digest, bearer_token):
            protected.add(child_digest)
            if child_digest not in visited:
                queue.append(child_digest)

    return protected


def run_cleanup(
    *,
    owner: str,
    owner_type: str,
    package: str,
    cut_off: timedelta,
    keep_n_most_recent: int,
    dry_run: bool,
    github: GitHubPackagesClient,
    registry: GhcrRegistryClient,
    now: datetime | None = None,
    log: Callable[[str], None] = print,
) -> CleanupResult:
    versions = github.list_versions(owner=owner, owner_type=owner_type, package=package)
    if versions is None:
        log(f"::notice::Container package '{package}' not found under {owner}; nothing to clean up.")
        return CleanupResult(
            package=package,
            total=0,
            candidates=0,
            protected=0,
            deleted=0,
            failed=0,
            remaining=0,
            dry_run=dry_run,
        )

    total = len(versions)
    if total == 0:
        log(f"Package '{package}' has 0 versions; nothing to clean up.")
        return CleanupResult(
            package=package,
            total=0,
            candidates=0,
            protected=0,
            deleted=0,
            failed=0,
            remaining=0,
            dry_run=dry_run,
        )

    current_time = now or datetime.now(timezone.utc)
    plan = plan_retention(
        versions,
        now=current_time,
        cut_off=cut_off,
        keep_n_most_recent=keep_n_most_recent,
    )
    if not plan.candidates:
        log(
            f"Package '{package}': {total} total versions, 0 untagged versions eligible for deletion "
            f"(cut_off={cut_off}, keep_n_most_recent={keep_n_most_recent})."
        )
        return CleanupResult(
            package=package,
            total=total,
            candidates=0,
            protected=0,
            deleted=0,
            failed=0,
            remaining=total,
            dry_run=dry_run,
        )

    repository = f"{owner.lower()}/{package}"
    try:
        protected_digests = collect_protected_digests(
            plan.keep,
            repository=repository,
            registry=registry,
        )
    except ProtectionError as exc:
        reason = f"{exc}; skipping deletion to protect multi-arch indices and attestations."
        log(f"::warning::{reason}")
        return CleanupResult(
            package=package,
            total=total,
            candidates=len(plan.candidates),
            protected=0,
            deleted=0,
            failed=0,
            remaining=total,
            dry_run=dry_run,
            aborted_reason=reason,
        )

    protected_skipped = 0
    deleted = 0
    failed = 0

    for candidate in reversed(plan.candidates):
        if candidate.name and candidate.name in protected_digests:
            protected_skipped += 1
            continue

        if dry_run:
            log(
                f"[dry-run] Would delete untagged version id={candidate.version_id} "
                f"digest={candidate.name} created_at={candidate.created_at.isoformat()}"
            )
            deleted += 1
            continue

        log(
            f"Deleting untagged version id={candidate.version_id} "
            f"digest={candidate.name} created_at={candidate.created_at.isoformat()}"
        )
        ok, err_msg = github.delete_version(
            owner=owner,
            owner_type=owner_type,
            package=package,
            version_id=candidate.version_id,
        )
        if ok:
            deleted += 1
        else:
            log(f"::warning::Failed to delete version {candidate.version_id} ({candidate.name}): {err_msg}")
            failed += 1

    remaining = total if dry_run else total - deleted
    log(
        f"GHCR cleanup summary for '{package}': total={total}, candidates={len(plan.candidates)}, "
        f"protected_children={protected_skipped}, deleted={deleted}, failed={failed}, "
        f"remaining={remaining}, dry_run={str(dry_run).lower()}."
    )
    return CleanupResult(
        package=package,
        total=total,
        candidates=len(plan.candidates),
        protected=protected_skipped,
        deleted=deleted,
        failed=failed,
        remaining=remaining,
        dry_run=dry_run,
    )


def _error_snippet(body: bytes, limit: int = 300) -> str:
    text = body.decode("utf-8", errors="replace").strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text or "<empty response>"


def write_outputs(result: CleanupResult, output_path: str | None) -> None:
    if not output_path:
        return
    with open(output_path, "a", encoding="utf-8") as fh:
        fh.write(f"deleted_count={result.deleted}\n")
        fh.write(f"protected_count={result.protected}\n")
        fh.write(f"failed_count={result.failed}\n")
        fh.write(f"remaining_count={result.remaining}\n")


def write_summary(result: CleanupResult, summary_path: str | None) -> None:
    if not summary_path:
        return
    mode = "Dry run" if result.dry_run else "Live"
    lines = [
        f"### GHCR Cleanup (`{result.package}` — {mode})",
        "",
        "| Total | Candidates | Protected Children | Deleted | Failed | Remaining |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {result.total} | {result.candidates} | {result.protected} | {result.deleted} | {result.failed} | {result.remaining} |",
        "",
    ]
    if result.aborted_reason:
        lines.append(f"> [!WARNING]\n> {result.aborted_reason}\n")
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def main() -> int:
    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        print("::error::Missing GH_TOKEN for GHCR cleanup.", file=sys.stderr)
        return 1

    repo_full = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" not in repo_full:
        print("::error::GITHUB_REPOSITORY must be set in 'owner/repo' format.", file=sys.stderr)
        return 1

    repo_owner_default, repo_name_default = repo_full.split("/", 1)
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "").strip() or repo_owner_default
    package_input = os.environ.get("INPUT_PACKAGE", "").strip()
    package = (package_input or repo_name_default).lower()

    try:
        cut_off = parse_cut_off(os.environ.get("INPUT_CUT_OFF", "14d") or "14d")
        keep_n_most_recent = parse_non_negative_int(
            os.environ.get("INPUT_KEEP_N_MOST_RECENT", "5") or "5",
            "keep-n-most-recent",
        )
        dry_run = parse_bool(os.environ.get("INPUT_DRY_RUN", "false"), "dry-run")
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com").strip() or "https://api.github.com"
    actor = os.environ.get("GITHUB_ACTOR", "").strip() or "x-access-token"

    github = GitHubPackagesClient(token=token, api_url=api_url)
    registry = GhcrRegistryClient(actor=actor, token=token)

    owner_type = os.environ.get("OWNER_TYPE", "").strip()
    if not owner_type:
        owner_type = github.get_owner_type(repo_full)

    result = run_cleanup(
        owner=owner,
        owner_type=owner_type,
        package=package,
        cut_off=cut_off,
        keep_n_most_recent=keep_n_most_recent,
        dry_run=dry_run,
        github=github,
        registry=registry,
    )

    write_outputs(result, os.environ.get("GITHUB_OUTPUT"))
    write_summary(result, os.environ.get("GITHUB_STEP_SUMMARY"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
