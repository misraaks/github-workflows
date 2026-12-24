# github-workflows

Centralized, public reusable GitHub Actions workflows for Vite+ and Cloudflare projects.

> **Why public?** On GitHub Free/Pro personal accounts, reusable workflows shared across repositories must live in a public repository. Keep this repository free of secrets, tokens, and private repository names.

## Available Workflows

| Workflow | Purpose | Runner Support | Key Inputs | Secrets |
| :--- | :--- | :--- | :--- | :--- |
| [`vp-ci.yml`](.github/workflows/vp-ci.yml) | Runs `setup-vp`, `vp run validate`, and optional extra shell commands | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `extra_commands` (`""`), `timeout_minutes` (`15`) | `CLOUDFLARE_API_TOKEN` (optional) |
| [`vp-update.yml`](.github/workflows/vp-update.yml) | Runs `vp migrate --no-interactive --no-editor --no-hooks`, `vp install`, `vp run validate`, optional extra shell commands, and opens a PR | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `base_branch` (`main`), `assignee` (`misraaks`), `reviewer` (`misraaks`), `extra_commands` (`""`) | None (`GITHUB_TOKEN`) |
| [`cloudflare-builds-sync.yml`](.github/workflows/cloudflare-builds-sync.yml) | Validates and syncs `cloudflare.builds.json` via `vp exec cf builds workers edit` | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `trigger_uuid` (required), `dry_run_command` (`vp run deploy:builds:dry-run`) | `CLOUDFLARE_API_TOKEN` (required) |

## Dependency Update & Review Policy

- **No auto-merge.** Dependency and toolchain update PRs are never merged automatically. Every update PR assigns and requests review from `misraaks` for a single weekly human review batch.
- **Weekly Monday morning cadence.** Scheduled update workflows and Dependabot checks run on Monday mornings (06:00 `America/New_York` for Dependabot; staggered Monday morning UTC crons for scheduled workflows such as `vp-update.yml`).
- **7-day cooldown.** Configure `cooldown.default-days: 7` on all third-party ecosystems (including third-party Docker images; `0` only for first-party `ghcr.io/misraaks/*`).

## Action Pinning Policy

- **First-party calls (`misraaks/github-workflows`):** **Never SHA-pin.** Reference `@main` in caller repositories so fixes and third-party action updates roll out automatically on merge with zero tag ceremony or per-repo pin-bump churn.
- **Third-party actions across all repositories (public, private, and this repository):** Every third-party action is pinned to its full 40-character commit SHA with a `# vX` / `# vX.Y.Z` comment and `persist-credentials: false` on `actions/checkout`. Updates arrive via weekly grouped Dependabot PRs.

## Self-Hosted Runner Toggle (`vars.USE_SELF_HOSTED_RUNNER`)

All reusable workflows evaluate the caller repository's `vars.USE_SELF_HOSTED_RUNNER` variable:

```yaml
runs-on: ${{ fromJSON((inputs.allow_self_hosted && vars.USE_SELF_HOSTED_RUNNER == 'true') && '["self-hosted", "linux"]' || '"ubuntu-26.04-arm"') }}
```

- When `vars.USE_SELF_HOSTED_RUNNER` is `'true'` (and `allow_self_hosted` is `true`), jobs run on `["self-hosted", "linux"]`.
- `voidzero-dev/setup-vp` automatically disables remote GitHub Actions caching (`cache` and `cache-toolchain`) on self-hosted runners because persistent stores are already local.
- When the variable is unset or `'false'`, or when a caller sets `allow_self_hosted: false`, jobs fall back to GitHub-hosted `ubuntu-26.04-arm`.

## Caller Workflow Examples

### `vp-ci.yml`

```yaml
name: CI

on:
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
  validate:
    uses: misraaks/github-workflows/.github/workflows/vp-ci.yml@main
    with:
      extra_commands: |
        vp exec cf deploy --dry-run
        if [ -n "${CLOUDFLARE_API_TOKEN:-}" ]; then
          vp run deploy:builds:dry-run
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
    uses: misraaks/github-workflows/.github/workflows/vp-update.yml@main
    with:
      base_branch: main
      assignee: misraaks
      reviewer: misraaks
      extra_commands: 'vp run build' # optional
```

### `cloudflare-builds-sync.yml`

```yaml
name: Deploy Cloudflare Builds Config

on:
  push:
    branches: [main]
    paths:
      - 'cloudflare.builds.json'
      - '.github/workflows/deploy-cloudflare.yml'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: deploy-cloudflare
  cancel-in-progress: false

jobs:
  sync:
    uses: misraaks/github-workflows/.github/workflows/cloudflare-builds-sync.yml@main
    with:
      trigger_uuid: '<cloudflare-builds-trigger-uuid>'
      dry_run_command: 'vp run deploy:builds:dry-run'
    secrets:
      CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}
```

## Per-Repository `dependabot.yml` Requirement

GitHub does not support sharing `.github/dependabot.yml` via reusable workflows. Each repository must maintain its own `.github/dependabot.yml` (grouping updates, configuring a 7-day cooldown on third-party ecosystems, setting `assignees` and `reviewers`, running weekly on Monday morning, and applying the `dependencies` label). For this repository's configuration, see [`.github/dependabot.yml`](.github/dependabot.yml).

## Local Validation

```bash
python3 -c '
import glob, yaml
for path in sorted(glob.glob(".github/**/*.yml", recursive=True)):
    with open(path, encoding="utf-8") as fh:
        yaml.safe_load(fh)
    print("OK:", path)
'
actionlint
```

## License

[MIT](LICENSE)
