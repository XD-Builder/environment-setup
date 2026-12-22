# Worktree-based development

Worktrees are the default development workflow. Each new change gets its own
worktree so features stay isolated and can be landed independently.

## When to use a worktree

- **Every new feature or fix** — create a dedicated worktree
- **Bugfixes with a different branch** — still use a worktree to avoid
  contaminating the session's working directory
- **Exploratory work** — safe sandbox, no risk to the main branch

## When NOT to use a worktree

- **Quick edits** (typo fixes, one-line changes) — edit in place
- **Read-only investigation** — no changes needed
- **Already in a worktree** — don't nest them

## Workflow

### Creating a worktree

```bash
# From the main workspace
cd /Users/haroldji/workspace/environment-setup
git worktree add \
  /Users/haroldji/workspace/environment-setup.worktree/<feature-name> \
  -b <feature-name> <base-branch>
```

### Working in a worktree

```bash
cd /Users/haroldji/workspace/environment-setup.worktree/<feature-name>
# Make changes, commit, push
git add .
git commit -m "feat: describe change"
git push origin <feature-name>
```

### Raising a PR

```bash
cd /Users/haroldji/workspace/environment-setup.worktree/<feature-name>
gh pr create --base master --title "feat: describe change" \
  --body "Short description of what changed and why."
```

### Landing and cleanup

```bash
# After PR is merged:
cd /Users/haroldji/workspace/environment-setup
git worktree remove /Users/haroldji/workspace/environment-setup.worktree/<feature-name>
git branch -d <feature-name>
```

## Naming convention

- Worktree path: `/Users/haroldji/workspace/environment-setup.worktree/<feature-name>`
- Branch name: same as feature name (e.g., `fix-run-shell-timeout`)
- Feature names: short, kebab-case, descriptive (`fix-run-shell-timeout`,
  `add-worktree-workflow`, `improve-ctx-window`)

## Automation

The agent should:
1. Check `git worktree list` before creating a new worktree
2. Use `git worktree add` with the base branch from the main workspace
3. Work exclusively in the worktree — never edit the main workspace
4. Raise a PR from the worktree branch before cleanup
5. Confirm merge before removing the worktree
