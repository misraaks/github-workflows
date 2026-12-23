## Summary

<!-- Briefly describe what this PR changes and why -->

## Verification Checklist

- [ ] All YAML files under `.github/` parse cleanly with `yaml.safe_load`
- [ ] `actionlint` (and `shellcheck` on any shell blocks/scripts) passes without errors
- [ ] All third-party actions use 40-character SHA pins with `# vX.Y.Z` comments and `persist-credentials: false`
- [ ] No secrets, tokens, or private repository names are included anywhere in this public repository
- [ ] `README.md` caller examples and input/secret tables stay synchronized with workflow definitions
