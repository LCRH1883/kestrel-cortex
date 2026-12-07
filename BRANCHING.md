# Branching and Merge Workflow

## Branch naming

```text
<scope>/<type>/<issue>-<short-description>
```

- **scope:** `core`, `shared`, `legal`, `platform`
- **type:** `feature`, `fix`, `refactor`, `perf`, `security`, `test`, `docs`, `research`, `release`, `hotfix`
- Lowercase kebab-case, e.g. `legal/feature/107-privilege-management`.

## Day-to-day workflow

```sh
git switch main && git pull --ff-only
git switch -c core/feature/123-audit-log
git fetch origin && git rebase origin/main
git push -u origin core/feature/123-audit-log
gh pr create --fill --base main
```

- Every PR requires 1 approval and green CI; paths in `.github/CODEOWNERS` require owner approval.
- Squash merge with a Conventional Commits title, e.g. `feat(core): audit log (#123)`.
- Delete the branch after merge.
- Keep PRs small (~400 changed lines where practical) and one migration per app per PR.
- Hotfixes branch from the product release tag (`legal/vX.Y.Z`), merge to `main`, and tag `legal/vX.Y.(Z+1)`.
