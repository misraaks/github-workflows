from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import unittest
from typing import Any

from ghcr_cleanup import (
    GhcrRegistryClient,
    GitHubPackagesClient,
    HttpResponse,
    PackageVersion,
    parse_bool,
    parse_cut_off,
    parse_next_link,
    parse_non_negative_int,
    plan_retention,
    run_cleanup,
)


def _json_response(status: int, payload: Any, headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(
        status=status,
        headers=headers or {},
        body=json.dumps(payload).encode("utf-8"),
    )


def _raw_version(
    version_id: int,
    digest: str,
    created_at: str,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": version_id,
        "name": digest,
        "created_at": created_at,
        "metadata": {"container": {"tags": tags or []}},
    }


class ParsersTest(unittest.TestCase):
    def test_parse_cut_off(self) -> None:
        self.assertEqual(parse_cut_off("14d"), timedelta(days=14))
        self.assertEqual(parse_cut_off("24H"), timedelta(hours=24))
        self.assertEqual(parse_cut_off("30m"), timedelta(minutes=30))
        self.assertEqual(parse_cut_off("7"), timedelta(days=7))
        self.assertEqual(parse_cut_off("7.0"), timedelta(days=7))
        self.assertEqual(parse_cut_off("0d"), timedelta(days=0))

        for invalid in ("", "-5d", "14w", "abc", "1.5d"):
            with self.assertRaises(ValueError):
                parse_cut_off(invalid)

    def test_parse_non_negative_int(self) -> None:
        self.assertEqual(parse_non_negative_int("5", "keep"), 5)
        self.assertEqual(parse_non_negative_int("5.0", "keep"), 5)
        self.assertEqual(parse_non_negative_int("0", "keep"), 0)
        for invalid in ("", "-1", "3.5", "five"):
            with self.assertRaises(ValueError):
                parse_non_negative_int(invalid, "keep")

    def test_parse_bool(self) -> None:
        self.assertTrue(parse_bool("true", "dry-run"))
        self.assertTrue(parse_bool("TRUE", "dry-run"))
        self.assertFalse(parse_bool("false", "dry-run"))
        self.assertFalse(parse_bool("", "dry-run"))
        with self.assertRaises(ValueError):
            parse_bool("maybe", "dry-run")

    def test_parse_next_link(self) -> None:
        header = '<https://api.github.com/users/me/packages/container/app/versions?page=2>; rel="next", <https://api.github.com/users/me/packages/container/app/versions?page=5>; rel="last"'
        self.assertEqual(
            parse_next_link(header),
            "https://api.github.com/users/me/packages/container/app/versions?page=2",
        )
        self.assertIsNone(parse_next_link('<https://api.github.com/foo?page=1>; rel="prev"'))
        self.assertIsNone(parse_next_link(None))


class RetentionPlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    def _ver(self, version_id: int, days_ago: int, tags: tuple[str, ...] = ()) -> PackageVersion:
        return PackageVersion(
            version_id=version_id,
            name=f"sha256:{version_id:064x}",
            tags=tags,
            created_at=self.now - timedelta(days=days_ago),
        )

    def test_keeps_tagged_recent_and_minimum_floor(self) -> None:
        versions = [
            self._ver(1, days_ago=1, tags=("latest",)),
            self._ver(2, days_ago=5),
            self._ver(3, days_ago=14),  # exact cutoff boundary => kept (>= cutoff_time)
            self._ver(4, days_ago=15),  # old untagged, kept to hit keep_n_most_recent=4
            self._ver(5, days_ago=20),  # eligible candidate
            self._ver(6, days_ago=30, tags=("v1.0.0",)),  # old but tagged => always kept
            self._ver(7, days_ago=40),  # eligible candidate
        ]
        # always_keep has 4 items (1, 2, 3, 6), so keep_n_most_recent=5 pulls in newest old untagged (#4)
        plan = plan_retention(versions, now=self.now, cut_off=timedelta(days=14), keep_n_most_recent=5)
        self.assertEqual({v.version_id for v in plan.keep}, {1, 2, 3, 4, 6})
        self.assertEqual([v.version_id for v in plan.candidates], [5, 7])

    def test_total_at_or_below_keep_floor_deletes_nothing(self) -> None:
        versions = [self._ver(1, days_ago=60), self._ver(2, days_ago=90)]
        plan = plan_retention(versions, now=self.now, cut_off=timedelta(days=14), keep_n_most_recent=5)
        self.assertEqual(len(plan.keep), 2)
        self.assertEqual(plan.candidates, ())


class RunCleanupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    def test_protects_multi_arch_children_nested_indices_and_attestations(self) -> None:
        index_digest = "sha256:" + "1" * 64
        amd64_digest = "sha256:" + "2" * 64
        nested_index_digest = "sha256:" + "3" * 64
        attestation_digest = "sha256:" + "4" * 64
        orphan_digest = "sha256:" + "5" * 64

        page1 = [
            _raw_version(10, index_digest, "2026-12-29T00:00:00Z", tags=["latest"]),
            _raw_version(11, amd64_digest, "2026-10-01T00:00:00Z"),
            _raw_version(12, nested_index_digest, "2026-10-01T00:00:00Z"),
        ]
        page2 = [
            _raw_version(13, attestation_digest, "2026-10-01T00:00:00Z"),
            _raw_version(14, orphan_digest, "2026-09-01T00:00:00Z"),
        ]

        deleted_urls: list[str] = []

        def fake_request(method: str, url: str, headers: dict[str, str]) -> HttpResponse:
            if method == "GET" and url.endswith("/users/misraaks/packages/container/demo/versions?per_page=100"):
                return _json_response(
                    200,
                    page1,
                    headers={"link": '<https://api.github.com/users/misraaks/packages/container/demo/versions?page=2>; rel="next"'},
                )
            if method == "GET" and url.endswith("versions?page=2"):
                return _json_response(200, page2)
            if method == "GET" and url.startswith("https://ghcr.io/token"):
                return _json_response(200, {"token": "pull-tok"})
            if method == "GET" and url.endswith(f"/manifests/{index_digest}"):
                return _json_response(
                    200,
                    {"manifests": [{"digest": amd64_digest}, {"digest": nested_index_digest}]},
                )
            if method == "GET" and url.endswith(f"/manifests/{nested_index_digest}"):
                return _json_response(
                    200,
                    {"manifests": [{"digest": attestation_digest}, {"digest": index_digest}]},  # includes cycle
                )
            if method == "GET" and url.endswith(f"/manifests/{amd64_digest}"):
                return _json_response(200, {"schemaVersion": 2, "layers": []})
            if method == "GET" and url.endswith(f"/manifests/{attestation_digest}"):
                return _json_response(200, {"schemaVersion": 2, "layers": []})
            if method == "DELETE":
                deleted_urls.append(url)
                return HttpResponse(status=204, headers={}, body=b"")
            raise AssertionError(f"Unexpected request: {method} {url}")

        gh = GitHubPackagesClient(token="tok", request_fn=fake_request, sleep_fn=lambda _: None)
        reg = GhcrRegistryClient(actor="misraaks", token="tok", request_fn=fake_request, sleep_fn=lambda _: None)

        result = run_cleanup(
            owner="misraaks",
            owner_type="User",
            package="demo",
            cut_off=timedelta(days=14),
            keep_n_most_recent=1,
            dry_run=False,
            github=gh,
            registry=reg,
            now=self.now,
            log=lambda _: None,
        )

        self.assertEqual(result.total, 5)
        self.assertEqual(result.candidates, 4)
        self.assertEqual(result.protected, 3)
        self.assertEqual(result.deleted, 1)
        self.assertEqual(result.failed, 0)
        self.assertEqual(result.remaining, 4)
        self.assertEqual(
            deleted_urls,
            ["https://api.github.com/users/misraaks/packages/container/demo/versions/14"],
        )

    def test_fails_closed_when_ghcr_manifest_inspection_errors(self) -> None:
        tagged_digest = "sha256:" + "a" * 64
        old_digest = "sha256:" + "b" * 64
        versions = [
            _raw_version(1, tagged_digest, "2026-12-29T00:00:00Z", tags=["latest"]),
            _raw_version(2, old_digest, "2026-09-01T00:00:00Z"),
        ]
        deleted_urls: list[str] = []

        def fake_request(method: str, url: str, headers: dict[str, str]) -> HttpResponse:
            if method == "GET" and "/versions" in url:
                return _json_response(200, versions)
            if method == "GET" and url.startswith("https://ghcr.io/token"):
                return _json_response(200, {"token": "pull-tok"})
            if method == "GET" and "/manifests/" in url:
                return HttpResponse(status=503, headers={}, body=b"upstream error")
            if method == "DELETE":
                deleted_urls.append(url)
                return HttpResponse(status=204, headers={}, body=b"")
            raise AssertionError(f"Unexpected request: {method} {url}")

        gh = GitHubPackagesClient(token="tok", request_fn=fake_request, sleep_fn=lambda _: None)
        reg = GhcrRegistryClient(actor="misraaks", token="tok", request_fn=fake_request, sleep_fn=lambda _: None)

        result = run_cleanup(
            owner="misraaks",
            owner_type="User",
            package="demo",
            cut_off=timedelta(days=14),
            keep_n_most_recent=1,
            dry_run=False,
            github=gh,
            registry=reg,
            now=self.now,
            log=lambda _: None,
        )

        self.assertIsNotNone(result.aborted_reason)
        self.assertEqual(result.deleted, 0)
        self.assertEqual(result.remaining, 2)
        self.assertEqual(deleted_urls, [])

    def test_404_package_not_found_is_clean_noop(self) -> None:
        def fake_request(method: str, url: str, headers: dict[str, str]) -> HttpResponse:
            return HttpResponse(status=404, headers={}, body=b'{"message":"Not Found"}')

        gh = GitHubPackagesClient(token="tok", request_fn=fake_request, sleep_fn=lambda _: None)
        reg = GhcrRegistryClient(actor="misraaks", token="tok", request_fn=fake_request, sleep_fn=lambda _: None)

        result = run_cleanup(
            owner="my-org",
            owner_type="Organization",
            package="nested/pkg",
            cut_off=timedelta(days=14),
            keep_n_most_recent=5,
            dry_run=False,
            github=gh,
            registry=reg,
            now=self.now,
            log=lambda _: None,
        )
        self.assertEqual(result.total, 0)
        self.assertEqual(result.deleted, 0)
        self.assertEqual(result.failed, 0)

    def test_org_endpoint_nested_package_dry_run_and_retry(self) -> None:
        old_digest = "sha256:" + "c" * 64
        versions = [_raw_version(99, old_digest, "2026-01-01T00:00:00Z")]
        seen_urls: list[str] = []
        attempts = {"list": 0}

        def fake_request(method: str, url: str, headers: dict[str, str]) -> HttpResponse:
            seen_urls.append(f"{method} {url}")
            if method == "GET" and "/versions" in url:
                attempts["list"] += 1
                if attempts["list"] == 1:
                    return HttpResponse(status=429, headers={"retry-after": "0"}, body=b"rate limited")
                return _json_response(200, versions)
            raise AssertionError(f"Unexpected request: {method} {url}")

        gh = GitHubPackagesClient(token="tok", request_fn=fake_request, sleep_fn=lambda _: None)
        reg = GhcrRegistryClient(actor="bot", token="tok", request_fn=fake_request, sleep_fn=lambda _: None)

        result = run_cleanup(
            owner="my-org",
            owner_type="Organization",
            package="team/service",
            cut_off=timedelta(days=14),
            keep_n_most_recent=0,
            dry_run=True,
            github=gh,
            registry=reg,
            now=self.now,
            log=lambda _: None,
        )

        self.assertEqual(attempts["list"], 2)
        self.assertEqual(
            seen_urls[0],
            "GET https://api.github.com/orgs/my-org/packages/container/team%2Fservice/versions?per_page=100",
        )
        self.assertEqual(result.deleted, 1)
        self.assertEqual(result.remaining, 1)


if __name__ == "__main__":
    unittest.main()
