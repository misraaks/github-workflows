# github-workflows

Centralized, public reusable GitHub Actions workflows and composite actions for Vite+, Cloudflare, Python (`uv`), and GHCR container projects.

> **Why public?** On GitHub Free/Pro personal accounts, reusable workflows shared across repositories must live in a public repository. Keep this repository free of secrets, tokens, private hostnames, and private repository names.

## Available Reusable Workflows

| Workflow | Purpose | Runner Support | Inputs (Defaults) | Secrets |
| :--- | :--- | :--- | :--- | :--- |
| [`vp-ci.yml`](.github/workflows/vp-ci.yml) | Runs `actions/setup-vp@main`, `vp run validate`, and optional extra shell commands | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `extra_commands` (`""`), `timeout_minutes` (`15`) | `CLOUDFLARE_API_TOKEN` (optional) |
| [`vp-update.yml`](.github/workflows/vp-update.yml) | Runs `vp migrate --no-interactive --no-editor --no-hooks`, `vp install`, auto-syncs `ARG VP_VERSION` in `Dockerfile` (when present), runs `vp run validate` + optional extra commands, opens a PR via `actions/commit-or-pr@main`, and optionally dispatches `trigger_ci_workflow` on `Protect main` repos | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `base_branch` (`main`), `assignee` (`misraaks`), `reviewer` (`misraaks`), `extra_commands` (`""`), `trigger_ci_workflow` (`""`) | None (`GITHUB_TOKEN`) |
| [`cloudflare-sync.yml`](.github/workflows/cloudflare-sync.yml) | Validates `CLOUDFLARE_API_TOKEN`, runs `actions/setup-vp@main`, and executes Cloudflare sync commands (Workers Builds, WAF, cache, rate-limit rules, etc.) | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `commands` (`vp run deploy:cloudflare`), `timeout_minutes` (`10`) | `CLOUDFLARE_API_TOKEN` (required) |
| [`docker-publish.yml`](.github/workflows/docker-publish.yml) | Optionally runs `pre_build_command`, builds, optionally smoke-tests, and publishes single-arch (`linux/arm64` or `linux/amd64`) or native multi-arch (`linux/amd64,linux/arm64`) images to GHCR, prunes untagged GHCR versions (`actions/ghcr-cleanup@main`), and optionally emits `image-published` `repository_dispatch`. Push, merge, cleanup, and dispatch run only on non-PR default-branch or tag refs. | Architecture-matched self-hosted (`ARM64`/`X64`) or `ubuntu-26.04-arm`/`ubuntu-26.04` (merge and post-publish on `["self-hosted", "linux"]` or `ubuntu-26.04-arm`) | `platforms` (`linux/arm64`), `allow_self_hosted` (`true`), `force_rebuild` (`false`), `tags` (`""`), `extra_tags` (`""`), `labels` (`""`), `build_args` (`""`), `pre_build_command` (`""`), `smoke_test_command` (`""`), `cache_scope` (`""`), `cache_mode` (`max`), `dispatch_repo` (`""`), `cleanup_ghcr` (`true`), `cleanup_package_name` (`""`), `cleanup_cut_off` (`14d`), `cleanup_keep_n_most_recent` (`5`), `timeout_minutes` (`20`) | `DEPLOY_DISPATCH_TOKEN`, `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN` (all optional) |
| [`uv-ci.yml`](.github/workflows/uv-ci.yml) | Runs `actions/setup-uv@main` (with `uv sync --locked` when `uv.lock` exists) and executes Python validation commands | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `commands` (`uv run ruff check . && uv run ruff format --check . && uv run ty check && uv run pytest`), `timeout_minutes` (`10`) | None |

## Available Composite Actions

All composite actions live under `actions/` and are referenced as `misraaks/github-workflows/actions/<name>@main` (including from reusable workflows in this repository—never `./actions/*`).

| Action | Purpose | Inputs (Defaults) | Outputs |
| :--- | :--- | :--- | :--- |
| [`actions/setup-vp`](actions/setup-vp/action.yml) | Wraps SHA-pinned `voidzero-dev/setup-vp` with lockfile detection and automatic `runner.environment != 'self-hosted'` cache gating | `version` (`""`), `run-install` (`'true'`), `working-directory` (`""`), `node-version` (`""`), `cache` (`'true'`), `cache-toolchain` (`'true'`) | `version`, `cache-hit` |
| [`actions/setup-uv`](actions/setup-uv/action.yml) | Wraps SHA-pinned `astral-sh/setup-uv` with automatic `runner.environment != 'self-hosted'` cache gating and optional `uv sync --locked` | `version` (`""`), `python-version` (`""`), `working-directory` (`""`), `sync` (`'true'`), `enable-cache` (`'true'`), `cache-dependency-glob` (`""`) | `uv-version`, `cache-hit` |
| [`actions/commit-or-pr`](actions/commit-or-pr/action.yml) | Opens a standardized PR via SHA-pinned `peter-evans/create-pull-request` (`mode: open-pr`) or commits to the base branch as `github-actions[bot]` with scoped per-command git auth compatible with `persist-credentials: false` (`mode: commit-to-main`) | `mode` (`open-pr`), `token` (`${{ github.token }}`), `base` (`main`), `branch` (`chore/automated-update`), `commit-message` (`'chore: automated update'`), `title` (`""`, defaults to `commit-message`), `body` (`""`), `add-paths` (`""`), `labels` (`dependencies`), `assignees` (`misraaks`), `reviewers` (`misraaks`), `delete-branch` (`'true'`), `push` (`'true'`) | `pull-request-number`, `pull-request-url`, `pull-request-operation` |
| [`actions/ghcr-cleanup`](actions/ghcr-cleanup/action.yml) | Zero-dependency Python stdlib cleanup for untagged GHCR versions via `actions/setup-uv@main` (`uv run --no-project`) with fail-closed OCI multi-arch and attestation child protection | `token` (`${{ github.token }}`), `package` (`""`), `cut-off` (`14d`), `keep-n-most-recent` (`'5'`), `dry-run` (`'false'`) | `deleted-count`, `protected-count`, `failed-count`, `remaining-count` |

## Self-Validation & Dependabot

- **Self-validation ([`ci.yml`](.github/workflows/ci.yml)):** Runs on `ubuntu-26.04-arm` for pushes to `main` (ignoring `**.md`), unfiltered PRs targeting `main`, and `workflow_dispatch`. Parses all YAML files under `.github/` and `actions/*/action.{yml,yaml}`, verifies every third-party `uses:` across `.github/workflows/*.{yml,yaml}` and `actions/*/action.{yml,yaml}` is pinned to a 40-character commit SHA with an exact `# vX.Y.Z` semver comment (exempting first-party `misraaks/github-workflows/*@main`), runs `actions/ghcr-cleanup` unit tests, and runs the official upstream `rhysd/actionlint:latest` Docker image (bundling `shellcheck` and `pyflakes`).
- **Centralized Dependabot grouping ([`.github/dependabot.yml`](.github/dependabot.yml)):** Tracks `github-actions` across `directories: ["/", "/actions/setup-vp", "/actions/setup-uv", "/actions/commit-or-pr", "/actions/ghcr-cleanup"]` in a single weekly Monday morning grouped PR (`groups.actions.patterns: ["*"]`, 7-day cooldown).

## Dependency Update & Review Policy

- **No auto-merge.** Dependency and toolchain update PRs are never merged automatically. Every update PR assigns and requests review from `misraaks` for a single weekly human review batch.
- **Weekly Monday morning cadence.** Scheduled update workflows and Dependabot checks run on Monday mornings (06:00 `America/New_York` for Dependabot; staggered Monday morning UTC crons for scheduled workflows such as `vp-update.yml`).
- **7-day cooldown.** Configure `cooldown.default-days: 7` on all third-party ecosystems (including third-party Docker images; `0` only for first-party `ghcr.io/misraaks/*`).

## Action Pinning Policy

- **First-party calls (`misraaks/github-workflows`):** **Never SHA-pin.** Reference `@main` in caller repositories (and inside reusable workflows) so fixes and third-party action updates roll out automatically on merge with zero tag ceremony or per-repo pin-bump churn.
- **Third-party actions across all repositories (public, private, and this repository):** Every third-party action is pinned to its full 40-character commit SHA with an exact `# vX.Y.Z` semver comment (never major-only `# vX`) and `persist-credentials: false` on `actions/checkout`. Updates arrive via weekly grouped Dependabot PRs.

## Self-Hosted Runner Toggle (`vars.USE_SELF_HOSTED_RUNNER`)

All reusable workflows evaluate the caller repository's `vars.USE_SELF_HOSTED_RUNNER` variable:

```yaml
runs-on: ${{ fromJSON((inputs.allow_self_hosted && vars.USE_SELF_HOSTED_RUNNER == 'true') && '["self-hosted", "linux"]' || '"ubuntu-26.04-arm"') }}
```

- When `vars.USE_SELF_HOSTED_RUNNER` is `'true'` (and `allow_self_hosted` is `true`), generic jobs run on `["self-hosted", "linux"]`, while `docker-publish.yml` build jobs route to `["self-hosted", "linux", "ARM64"]` or `["self-hosted", "linux", "X64"]` to match the target platform.
- Remote GitHub Actions caches (`actions/setup-vp`, `actions/setup-uv`, and BuildKit `type=gha`) are automatically disabled on self-hosted runners because persistent stores and DinD layer caches are already local.
- When the variable is unset or `'false'`, or when a caller sets `allow_self_hosted: false`, jobs fall back to GitHub-hosted `ubuntu-26.04-arm` (or `ubuntu-26.04` for `linux/amd64` builds).

## Caller Workflow Examples

Caller stubs omit inputs that match the workflow defaults (`allow_self_hosted: true`, `base_branch: main`, `assignee: misraaks`, `reviewer: misraaks`, `cache_mode: max`, `cleanup_ghcr: true`).

### `vp-ci.yml`

Offline checks (including `build` and offline `deploy:dry-run`) live in `vite.config.ts` `validate.dependsOn`; use `extra_commands` only for token-gated or environment-specific checks such as `vp run deploy:cloudflare:dry-run`. Use job ID `ci` so the emitted check context is `ci / Validate`:

- **Private repos**: Trigger on `pull_request` (with optional `paths-ignore`) + `workflow_dispatch` (omit `on.push` to avoid redundant post-merge minutes).
- **Public `Protect main` repos**: Trigger on `push` (with `paths-ignore: ['**.md']`) + **unfiltered** `pull_request` + `workflow_dispatch`, and set `allow_self_hosted: false`.

```yaml
name: CI

on:
  # Public repos: add push: { branches: [main], paths-ignore: ['**.md'] } and omit paths-ignore on pull_request
  pull_request:
    branches: [main]
    paths-ignore:
      - '**/*.md'
      - '.github/dependabot.yml'
      - '.gitignore'
      - 'LICENSE'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  ci:
    uses: misraaks/github-workflows/.github/workflows/vp-ci.yml@main
    with:
      extra_commands: |
        if [ -n "${CLOUDFLARE_API_TOKEN:-}" ]; then
          vp run deploy:cloudflare:dry-run
        fi
    secrets:
      CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}
```

### `vp-update.yml`

```yaml
name: Update Vite+

on:
  schedule:
    - cron: '0 11 * * 1'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: update-vite-plus
  cancel-in-progress: true

jobs:
  update:
    permissions:
      contents: write
      pull-requests: write
      # actions: write # required only when setting trigger_ci_workflow on Protect main repos
    uses: misraaks/github-workflows/.github/workflows/vp-update.yml@main
    # Public Protect main repos:
    # with:
    #   allow_self_hosted: false
    #   trigger_ci_workflow: ci.yml
```

### `cloudflare-sync.yml`

```yaml
name: Deploy Cloudflare Config

on:
  push:
    branches: [main]
    paths:
      - 'cloudflare.*.json'
      - '.github/workflows/deploy-cloudflare.yml'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: deploy-cloudflare
  cancel-in-progress: false

jobs:
  deploy:
    uses: misraaks/github-workflows/.github/workflows/cloudflare-sync.yml@main
    secrets:
      CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}
```

### `docker-publish.yml`

Untagged GHCR cleanup runs automatically after default-branch and tag publishes (`cleanup_ghcr: true`); non-default-branch `workflow_dispatch` runs build and smoke-test without pushing, cleaning up, or dispatching:

```yaml
name: Create and publish a Docker image

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
  schedule:
    - cron: '0 8 * * 1'
  workflow_dispatch:
    inputs:
      force_rebuild:
        description: 'Force rebuild without BuildKit cache'
        required: false
        default: false
        type: boolean

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  publish:
    permissions:
      contents: read
      packages: write
    uses: misraaks/github-workflows/.github/workflows/docker-publish.yml@main
    with:
      platforms: linux/arm64 # or 'linux/amd64', or 'linux/amd64,linux/arm64'
      force_rebuild: ${{ inputs.force_rebuild == true }}
      pre_build_command: 'bash -n entrypoint.sh' # optional
      smoke_test_command: './scripts/smoke-test.sh' # optional
      dispatch_repo: <owner>/<deploy-repo> # optional
    secrets:
      DEPLOY_DISPATCH_TOKEN: ${{ secrets.DEPLOY_DISPATCH_TOKEN }}
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

### `uv-ci.yml`

```yaml
name: CI

on:
  pull_request:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  ci:
    uses: misraaks/github-workflows/.github/workflows/uv-ci.yml@main
```

### Composite Actions

Repository-specific workflows can call the composite actions directly without pinning third-party actions locally:

```yaml
steps:
  - uses: actions/checkout@<40-char-sha> # vX.Y.Z
    with:
      persist-credentials: false
  - uses: misraaks/github-workflows/actions/setup-vp@main
  - run: vp run sync
  - id: cpr
    uses: misraaks/github-workflows/actions/commit-or-pr@main
    with:
      branch: chore/automated-sync
      commit-message: 'chore: automated sync'
```

## Per-Repository `dependabot.yml` Requirement

GitHub does not support sharing `.github/dependabot.yml` via reusable workflows. Each repository must maintain its own `.github/dependabot.yml` (grouping updates, configuring a 7-day cooldown on third-party ecosystems, setting `assignees` and `reviewers`, running weekly on Monday morning, and applying the `dependencies` label—including a `github-actions` block as a safety net). For this repository's configuration, see [`.github/dependabot.yml`](.github/dependabot.yml).

## Local Validation

Run the same checks as [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

```bash
python3 - <<'PYEOF'
import glob, yaml
files = sorted(
    set(
        glob.glob(".github/**/*.yml", recursive=True)
        + glob.glob(".github/**/*.yaml", recursive=True)
        + glob.glob("actions/*/action.yml")
        + glob.glob("actions/*/action.yaml")
    )
)
for path in files:
    with open(path, encoding="utf-8") as fh:
        yaml.safe_load(fh)
    print("OK:", path)
PYEOF

python3 -m unittest discover -s actions/ghcr-cleanup -p "test_*.py" -v
docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest -color
```

## License

[MIT](LICENSE)
