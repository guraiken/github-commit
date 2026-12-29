# github-commit

A Claude Code and Google Antigravity plugin that turns uncommitted working-tree changes into a clean series of semantic **Conventional Commits** on the current branch — without creating branches, adding `Co-Authored-By` trailers, or pushing without confirmation.

## What it does

- **Plans and groups changes** (`skills/github-commit/plan.py`): inspects status, numstat and hunk headers, orders groups from inner layers out, and ignores local/temporary/agent leftovers.
- **Screens diffs before staging**: flags secrets, tokens, private keys, personal data, and non-generic terms when committing skills.
- **Cleans the added code** (`skills/github-commit/comments.py`): removes comments that do not explain a business rule and leftover `console.log` calls, without touching code that was already there.
- **Partial staging without `git add -p`** (`skills/github-commit/stage.py`): lists numbered hunks per file and stages only selected changes straight into the index.
- **Release notes & version tags**: updates the project's changelog/release notes file and manages local `X.Y.Z` tags when applicable.
- **Final verification** (`skills/github-commit/finish.py`): prints the commit list and every comment that was kept, checks that no `Co-Authored-By` or `Generated with` trailer slipped in, and asks before pushing.

Helper scripts use Python 3.8+ standard library only.

## Install

### Google Antigravity

Clone into your global plugins folder (or `.agents/plugins/github-commit` inside a workspace):

```bash
git clone https://github.com/guraiken/github-commit ~/.gemini/config/plugins/github-commit
```

Alternatively, clone anywhere and register it in `~/.gemini/config/plugins.json`. Antigravity discovers `plugin.json` and `skills/github-commit/SKILL.md` automatically.

### Claude Code

```text
/plugin marketplace add guraiken/github-commit
/plugin install github-commit@github-commit
```
