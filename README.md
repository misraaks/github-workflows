# github-workflows

Centralized, public reusable GitHub Actions workflows for Vite+, Dependabot, and Cloudflare projects.

> **Why public?** On GitHub Free/Pro personal accounts, reusable workflows shared across repositories must live in a public repository. Keep this repository free of secrets, tokens, and private repository names.

## Available Workflows

| Workflow | Purpose | Runner Support | Key Inputs | Secrets |
| :--- | :--- | :--- | :--- | :--- |
| [`vp-ci.yml`](.github/workflows/vp-ci.yml) | Runs `setup-vp`, `vp run validate`, and optional extra shell commands | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `extra_commands` (`""`), `timeout_minutes` (`15`) | `CLOUDFLARE_API_TOKEN` (optional) |
| [`vp-update.yml`](.github/workflows/vp-update.yml) | Runs `vp migrate --no-interactive --no-editor --no-hooks`, `vp install`, `vp run validate`, and opens a PR | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `base_branch` (`main`), `assignee` (`misraaks`) | None (`GITHUB_TOKEN`) |
| [`dependabot-label.yml`](.github/workflows/dependabot-label.yml) | Labels eligible minor/patch/Docker Dependabot PRs with `automerge` (skips `github-actions` and `.github/workflows/**`) | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`) | None (`GITHUB_TOKEN`) |
| [`dependabot-automerge-private.yml`](.github/workflows/dependabot-automerge-private.yml) | Merges labeled Dependabot PRs after `workflow_run` confirms required checks passed | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `pr_number` (`""`), `head_branch` (`""`) | None (`GITHUB_TOKEN`) |
| [`dependabot-automerge-public.yml`](.github/workflows/dependabot-automerge-public.yml) | Enables `gh pr merge --auto --squash` for eligible Dependabot PRs on `pull_request` | GitHub-hosted `ubuntu-26.04` only | None | None (`GITHUB_TOKEN`) |
| [`cloudflare-builds-sync.yml`](.github/workflows/cloudflare-builds-sync.yml) | Validates and syncs `cloudflare.builds.json` via `vp exec cf builds workers edit` | Caller-scoped self-hosted toggle or `ubuntu-26.04-arm` | `allow_self_hosted` (`true`), `trigger_uuid` (required), `dry_run_command` (`vp run deploy:builds:dry-run`) | `CLOUDFLARE_API_TOKEN` (required) |

## Action Pinning Policy

- **First-party calls (`misraaks/github-workflows`):** **Never SHA-pin.** Reference `@main` in caller repositories so fixes and third-party action updates roll out automatically on merge with zero tag ceremony or per-repo pin-bump churn.
- **Third-party actions inside this repository:** Every third-party action is pinned to its full 40-character commit SHA with a `# vX.Y.Z` comment and `persist-credentials: false` on `actions/checkout`. Updates arrive centrally via weekly Dependabot PRs.

## Self-Hosted Runner Toggle (`vars.USE_SELF_HOSTED_RUNNER`)

Workflows that support self-hosted runners evaluate the caller repository's `vars.USE_SELF_HOSTED_RUNNER` variable:

```yaml
runs-on: ${{ fromJSON((inputs.allow_self_hosted && vars.USE_SELF_HOSTED_RUNNER == 'true') && '["self-hosted", "linux"]' || '"ubuntu-26.04-arm"') }}
```

- When `vars.USE_SELF_HOSTED_RUNNER` is `'true'` (and `allow_self_hosted` is `true`), jobs run on `["self-hosted", "linux"]`.
- `voidzero-dev/setup-vp` automatically disables remote GitHub Actions caching (`cache` and `cache-toolchain`) on self-hosted runners because persistent stores are already local.
- When the variable is unset or `'false'`, or when a caller sets `allow_self_hosted: false`, jobs fall back to GitHub-hosted `ubuntu-26.04-arm`.
- `dependabot-automerge-public.yml` always runs on GitHub-hosted `ubuntu-26.04`.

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
  group: ci-${{ github.workflow }}-${{ github.ref }}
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
```

### `dependabot-label.yml`

```yaml
name: Label Eligible Dependabot PRs

on:
  pull_request:
    branches: [main]
    types: [opened, synchronize, reopened, ready_for_review]

permissions:
  contents: read
  pull-requests: read

jobs:
  label:
    permissions:
      contents: read
      pull-requests: write
    uses: misraaks/github-workflows/.github/workflows/dependabot-label.yml@main
```

### `dependabot-automerge-private.yml`

```yaml
name: Dependabot Auto-Merge

on:
  workflow_run:
    workflows: ['CI', 'Label Eligible Dependabot PRs']
    types: [completed]

permissions:
  contents: read

concurrency:
  group: dependabot-automerge-${{ github.event.workflow_run.head_branch }}
  cancel-in-progress: false

jobs:
  automerge:
    if: github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.conclusion == 'success' && github.event.workflow_run.actor.login == 'dependabot[bot]'
    permissions:
      contents: write
      pull-requests: write
      actions: write
      checks: read
    uses: misraaks/github-workflows/.github/workflows/dependabot-automerge-private.yml@main
```

### `dependabot-automerge-public.yml`

```yaml
name: Dependabot Auto-Merge

on:
  pull_request:
    branches: [main]
    types: [opened, synchronize, reopened, ready_for_review]

permissions:
  contents: read
  pull-requests: read

jobs:
  automerge:
    if: github.actor == 'dependabot[bot]' && github.event.pull_request.user.login == 'dependabot[bot]'
    permissions:
      contents: write
      pull-requests: write
    uses: misraaks/github-workflows/.github/workflows/dependabot-automerge-public.yml@main
```

### `cloudflare-builds-sync.yml`

```yaml
name: Deploy Cloudflare Builds Config

on:
  push:
    branches: [main]
    paths:
      - 'cloudflare.builds.json'
      - '.github/workflows/deploy-cloudflare-builds.yml'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: deploy-cloudflare-builds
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

GitHub does not support sharing `.github/dependabot.yml` via reusable workflows. Each repository must maintain its own `.github/dependabot.yml` (grouping updates, configuring a 7-day cooldown, assigning reviewers, and applying the `dependencies` label). For this repository's configuration, see [`.github/dependabot.yml`](.github/dependabot.yml).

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
