# github-commit

A plugin for Claude Code and Google Antigravity that splits your uncommitted changes into separate commits, with messages in the Conventional Commits format.

It commits on the branch you are on. It never creates branches, never adds `Co-Authored-By`, and only pushes if you say yes.

## What happens when you run it

1. It lists the changed files and groups the ones that belong together. Temporary files, caches and plan files are left out.
2. It checks the added lines for passwords, tokens, private keys and personal data. If it finds any, it stops and asks you before committing them.
3. It removes comments that don't explain a business rule and rewrites the ones that stay, so they are short and plain. In style files it removes every comment. Only new or changed lines are touched.
4. It removes `console.log` calls, unless you are still debugging, fixing a bug or building the feature. `console.error`, `console.warn` and `console.info` always stay.
5. It makes one commit per change. If a file has two unrelated changes, each one goes in its own commit.
6. It updates the changelog and creates the version tag, if the project uses them.
7. It shows the commits and every comment that was kept, then asks if you want to push.

Changes to READMEs and other docs are only committed if you agree.

## Requirements

- Git
- Python 3.8 or later (no packages to install)

## Install

### Claude Code

```text
/plugin marketplace add guraiken/github-commit
/plugin install github-commit@github-commit
```

### Google Antigravity

Clone it into your plugins folder:

```bash
git clone https://github.com/guraiken/github-commit ~/.gemini/config/plugins/github-commit
```

To use it in a single workspace, clone it into `.agents/plugins/github-commit` instead. You can also clone it anywhere and add the path to `~/.gemini/config/plugins.json`.

## Use

In Claude Code, run:

```text
/github-commit:github-commit
```

Or ask for it in your own words, for example "commit this in separate commits".

## Scripts

The skill runs these for you, but they also work on their own. They are in `skills/github-commit/`.

| Script | What it does |
|---|---|
| `plan.py` | Groups the changed files and checks for sensitive data |
| `comments.py` | Lists the comments and `console.log` calls you added |
| `stage.py` | Stages only some of the changes in a file |
| `finish.py` | Shows the commits that were made and what was left out |

## License

[MIT](LICENSE)
