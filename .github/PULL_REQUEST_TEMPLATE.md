## Summary

<!-- Briefly describe what this PR changes and why -->

## Verification Checklist

- [ ] All YAML files under `.github/` and `actions/*/action.{yml,yaml}` parse cleanly with `yaml.safe_load`
- [ ] `python3 -m unittest discover -s actions/ghcr-cleanup -p "test_*.py" -v` passes
- [ ] `actionlint` (and `shellcheck` on any shell blocks/scripts) passes without errors
- [ ] All third-party actions use 40-character SHA pins with `# vX.Y.Z` comments and `persist-credentials: false`
- [ ] No secrets, tokens, or private repository names are included anywhere in this public repository
- [ ] `README.md` caller examples and input/secret tables stay synchronized with workflow definitions
