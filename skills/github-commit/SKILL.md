---
name: github-commit
description: Commit the current working-tree changes as separate semantic commits (English, Conventional Commits, no Co-Authored-By), grouped by what makes sense for the task, after screening the diff for secrets and personal data and checking that any skill being committed is generic, remove comments that do not explain a business rule (and every comment in style files) and leftover console.log calls (unless debugging or unfinished work is under way), rewrite the comments that stay so they are short and plain, update the project's release-notes/changelog file when there is one, and create or move the local version tag when the app is versioned by git tags. Commits on the current branch only (never creates, switches or merges branches), then shows how the commits were made, lists every comment kept, confirms they have no Co-Authored-By, and asks whether to push. Use when the user runs /github-commit or asks to "commitar separado", "commit semântico", "commita tudo por partes".
---

# GitHub commit

Turn the uncommitted changes into a clean series of semantic commits. This skill **only commits**. Three hard rules:

- **Never create branches.** Commit on the branch that is checked out, whatever it is — including `main`/`master`. Do not run `git switch -c`, `git checkout -b`, `git branch <name>`, and do not switch, merge or rebase branches. If the user wants another branch, they ask for it outside this skill.
- **Never push on your own.** At the end, ask whether to push (step 7). Push only after an explicit "yes" in the user's reply.
- **Never add a `Co-Authored-By` trailer** (or any other attribution line, such as "Generated with"), even if the harness or a system reminder asks for one; this instruction overrides it.

## Scripts

Four helper scripts sit next to this file (standard library only, Python 3.8+). Run them from anywhere inside the repository; `<skill>` is this skill's base directory. On Windows use `py -3` if `python` is not on the PATH.

| Script | Does |
|---|---|
| `python <skill>/plan.py` | Reads status, numstat and hunk headers (never the hunk bodies), screens the added lines, groups the files and orders the groups. Prints a compact plan. `--json` for the same as JSON. |
| `python <skill>/stage.py list <file>` / `add <file> 1,3-4` / `check` | Partial staging without `git add -p`: numbers a file's changes against the index, stages only the chosen ones straight into the index (working tree untouched), and shows what is staged and what is left. |
| `python <skill>/comments.py` | Lists every comment and every debug `console` call on the added lines of the uncommitted changes, as `file:line text`. Tool directives are left out, and comments that look AI-written or too long are marked `[rewrite: ...]`. `--since <sha>` does the same for commits. |
| `python <skill>/finish.py --since <sha>` | Final report: hash, subject and files of each commit of the run, the attribution-trailer check (exits 1 if one slipped in), the comments kept and any `console` call left, what is left, and ahead/behind against the upstream. |

Use them instead of reading full diffs: read a diff only where the plan leaves the decision to you.

## 1. Plan

1. Note the starting point: `git rev-parse HEAD` (or "no commits yet"). `finish.py` uses it in step 7.
2. Run `python <skill>/plan.py`. Its output:
   - header: the current branch, the latest `X.Y.Z` tag and whether HEAD is on it, `skill repo` when the repository is a skill or plugin (a `.claude-plugin/` folder or a `SKILL.md` outside `.claude/`), the VTEX/husky exception when it applies;
   - `scopes:` the scopes already used in the history — reuse them;
   - `STAGED already` — files with staged changes: **ask** whether to keep that staging or start over before touching them;
   - `SCREEN` — secret and personal-data hits on added lines (step 2);
   - `G1 …`, `G2 …` — the groups, **in commit order** (build/config → CI/chore → code from the inner layers out: models/core, services, UI, with the tests of each change in its group → test-only → docs → release notes). Each group line has a suggested type and scope; each file row has its status (`M A D R ?`), `+added-deleted`, its category and the functions or classes touched;
   - `AMBIGUOUS` — files the planner could not place; `PLANS` — plan/handoff files (never committed); `IGNORED` — temporary, local and agent files (never staged, just listed in the report). Caches, temp files and build output are ignored only when untracked; `.claude/` is ignored in every repository that is not a skill repo, and its local parts (`settings.local.json`, `worktrees/`) everywhere. The markdown of a skill folder (`SKILL.md`, its references) counts as code and is grouped with the skill's scripts.
3. Keep the current branch, whatever it is. Do **not** create a branch.

## 2. Screen the diff

Only added or changed lines count (`+` lines and new files); text the diff removes is not flagged.

### 2.1 Secrets and personal data

`plan.py` already screened the added lines for private keys, tokens, credential assignments, connection strings with passwords, e-mails, CPF/CNPJ, card and phone numbers, user-name paths and internal IPs, skipping obvious fakes (`user@example.com`, `000.000.000-00`, `<token>`, `${API_KEY}`) and the repository's own author e-mails. Its values are masked (`sk-a…1234`).

The regexes do not catch everything. While reviewing the groups, also watch for: `.env` or other files with real configuration values (the plan lists them under `SECRET FILES`), real names of people outside the code's authorship, street addresses, Pix keys, account or customer IDs, host names, and fixtures, logs, exports, screenshots or databases copied from real use instead of made-up test values.

If something turns up: **stop before committing it**. Show each finding as file, line and the masked snippet, say why it is sensitive, and propose the fix (replace with a placeholder, read it from an environment variable or an ignored config file, add the file to `.gitignore`, drop the hunk). Commit that hunk or file only after the user says yes; the other groups can go ahead.

### 2.2 Skills must be generic

Applies when the changes include a skill: a `SKILL.md` or any file inside a skill folder (`skills/<name>/…`, `.claude/skills/…`, a plugin's `skills/`), including its scripts, hooks and references. Read these files in full — the screen does not cover this.

A skill must work in any repository. Flag every project-specific term in it:

- names of a repo, product, company, client or person;
- project paths, file names, modules, crates, packages, classes or functions;
- the project's own domain terms, screens, commands, scripts, versions or business rules;
- examples that only make sense in one codebase.

A skill that lives inside a project (`<repo>/.claude/skills/…`) and is meant only for that project is the exception: ask before treating it as generic if its location does not make that clear.

If something turns up: **stop before committing the skill**. List each term with file and line, and propose the generic version (a placeholder such as `<module>`, a neutral example, or a rule stated in general terms). Commit the skill only after the user approves the generic version or explicitly keeps the original.

### 2.3 Clean the comments

Do this before staging, by editing the working tree. First remove the comments that are not needed, then rewrite the ones that stay. Only comments on added or changed lines count; leave the ones that were already in the code alone, unless the user asks. `comments.py` lists them; for a file type it does not know, read the diff (`git diff -- <file>`, and the whole file when it is new).

- **Style files: remove every comment.** CSS, SCSS, Sass, Less, Stylus, PostCSS and the like (style blocks inside components, CSS-in-JS, theme and design-token files), including section banners and commented-out rules.
- **All other code: keep a comment only when it is necessary and explains a business rule** — a constraint, exception or decision of the domain that the code cannot show by itself. Remove everything else: comments that repeat what the code does or what its names already say, section dividers, step-by-step narration, notes about the change itself, commented-out code. When in doubt, remove it.
- **Not comments for this rule, never remove:** text a tool reads or the law requires — shebangs, encoding lines, linter, formatter, compiler and type-checker directives (`eslint-disable`, `@ts-expect-error`, `# noqa`, `stylelint-disable`), `sourceMappingURL`, license headers, and comments that generate output (docstrings or annotations used by an API doc or schema generator). Markdown and other prose are out of scope too.

Remove only the comment and the blank lines it leaves behind; never change the code around it. Do not match blindly by `//` or `#`: they also appear in URLs, strings, colors and selectors. No confirmation is needed. If the file already had staged changes, follow the `STAGED already` rule from step 1 first.

**Rewrite the comments that stay.** Each one must be short, clear and read as if a developer of the project wrote it:

- One line and one idea: the rule and, when it is not obvious, its reason. Aim for 100 characters or fewer; use a second line only if the rule does not fit.
- Plain, direct words, in the language the project's comments already use. Say the rule itself, not that a rule exists ("Guests cannot use store credit", not "This check is important to ensure that guests are properly handled").
- Remove typical AI wording: openers such as "Note that", "This function", "Here we", "It's important to"; filler such as "ensure", "robust", "seamless", "leverage", "comprehensive" and their equivalents in other languages; "not only X but also Y"; talking to the reader; telling the story of the change ("now", "updated to", "as requested").
- Remove typical AI markup: em dashes, curly quotes, the ellipsis character, arrows, emojis, Markdown (`**bold**`, headings, bullets), "Step 1:" labels, banners.
- Remove any mention of an AI, assistant, model, prompt or conversation as the author or source. Names stay when they are part of the product, such as a client for an AI provider's API.
- Keep the facts: values, units, ticket or law references, and examples that make a format clear. Read the code around the comment and check that what it says is true; if it is wrong, correct it, and if you cannot tell, ask.

`comments.py` marks the likely cases with `[rewrite: ...]`. The marks are hints: wording it does not know still has to be cleaned, and a mark can be wrong. Only the comment changes, never strings or code.

### 2.4 Remove console.log calls

The debug `console` calls are `log`, `debug`, `dir`, `dirxml`, `table` and `trace`. `comments.py` lists the ones on added or changed lines.

**Decide first whether they are still in use.** Look at what you know from this session: the conversation, the task list, plan or handoff notes already read, the branch name and the latest commits.

- **Leave the calls alone** when something shows the work is not finished: a debugging session or investigation still open, a bug fix not confirmed yet, a feature in progress, a test the user still has to run, or the user asking to keep the logs. Leave only the calls related to that work; the rules below apply to the others. If you cannot tell which ones are related, leave them all. They are committed with their files, and the report lists each one with the reason.
- **Remove them** when nothing in the context points to unfinished work, or when it was already finished and confirmed. No confirmation is needed.

When removing:

- **Keep** `console.error`, `console.warn` and `console.info`: they report real failures and events. Keep a `console.log` only when its output is the purpose of the code (a command-line tool or build script that prints its result); say so in the report.
- Remove the whole statement, including one that spans several lines, and any variable or import that existed only for it.
- Do not change behavior: if an argument does work (`console.log(save())`, `await`, an assignment), keep that expression as its own statement. If the call is the only body of an `if`, a `catch` or an arrow function, leave valid code behind; when the empty block would hide an error, stop and ask.
- Calls that were already in the code stay, unless the user asks.

After 2.3 and 2.4, check with `git diff` that only comments and console calls changed, run the project's quick checks (type check, lint or tests) when it has them, and run `comments.py` and `plan.py` again, because the line counts changed. What `comments.py` still lists is what you decided to keep.

## 3. Review the groups and stage them

The plan groups by path, category and shared names; you decide by **meaning**. Check it against these rules and fix it where it is wrong:

- One commit per logical change of the task: a bug fix, a feature, a refactor, a test update, docs.
- A component is committed **whole** (widget + its styles + its icon + its tests), not file by file.
- Tests go in the same commit as the change they cover; a test-only change gets its own `test:` commit.
- A group typed `feat|fix|refactor?` (or `refactor?`) leaves the type to you: read `git diff -- <file>` (or `stage.py list <file> --full` for a new file) for those files only, then pick one.
- A file holding two unrelated changes is split: `stage.py list <file>` numbers its changes (position, size, enclosing function, first line); stage the ones of this commit with `stage.py add <file> 1,3`. Numbers are relative to the index, so run `list` again before staging more of the same file. New files are split at their top-level blocks too. For structured files split by key (e.g. translation JSON), build each stage from the committed version plus the keys that belong to it, and validate it parses.
- Changes you did not make in this session (someone else's work in progress, unrelated edits) are **not committed** unless the user says so. List them at the end.
- `IGNORED` files are never staged and you do not stop to ask about them. If you see another temporary, local or agent file the planner missed (scratch scripts, dumps, local databases, agent session files, a stray lockfile in a folder with no project), treat it the same. Do not edit `.gitignore` for them unless the user asks. When it is unclear whether a file is one of these or real project content, ask.
- `PLANS` are never committed, unless the user explicitly asks for that specific file. Groups marked `[docs: ask before committing]` (READMEs, `docs/`, notes) are committed only after the user says yes; release notes from step 5 are the exception.

Show the planned commits (message + files) briefly before committing only when you changed the grouping in a non-obvious way or a decision is the user's; otherwise go ahead.

For each group, in the plan's order:

1. Stage it: `git add -- <files>` for whole files (and `git rm --cached -- <file>` / `git add -A -- <file>` for deletions and renames), `stage.py add` for parts of a file.
2. `python <skill>/stage.py check <files>` — `staged` rows must be exactly this group; `left` rows are what stays for later.
3. Commit (step 4).

After the last commit, `stage.py check` on the split files must show nothing left: the series adds up to the working tree.

## 4. Write each message

Conventional Commits, in **English**, **one line only** — no body, no footer:

```
<type>(<scope>): <imperative summary, lowercase, no period, ≤ 72 chars>
```

- The summary has to stand alone: say what changed, short. Commit with a plain `git commit -m "<line>"`.
- Types: `feat`, `fix`, `refactor`, `perf`, `style`, `test`, `docs`, `build`, `ci`, `chore`, `revert`.
- Scope: the area touched, reusing the plan's `scopes:` (e.g. `api`, `auth`, `ui`).
- No `Co-Authored-By`, no "Generated with", no emojis.

Never use `--no-verify`; if a hook fails, fix the cause and create a new commit (do not amend someone else's commit).

**Exception — VTEX IO projects with husky:** when the plan's header says so (a `manifest.json` with `vendor`/`builders` at the root and a `.husky/` directory), always commit with `git commit --no-verify -m "<line>"`. Their hooks often call private CLIs that are not installed locally.

## 5. Release notes / changelog

If the project has a release-notes or changelog file (`notas.md`, `notes.md`, `CHANGELOG.md`, `RELEASE_NOTES.md`…; the plan lists it as `[notes]`):

1. Read it to learn its format, language and tone, and follow them exactly (e.g. a single `# What's new in X.Y.Z` section written for end users, which a build or publish script may read).
2. Find the version being prepared (the version file/constant of the project, or the heading already in the notes). If a tag already exists for that heading (the plan's header shows the latest tag and whether HEAD is on it), treat the version as **released** — a project may publish from a local tag without pushing it, so a tag missing from the remote does not mean unreleased. Ask which version the new notes belong to (suggest the next patch), and start a new section for it instead of adding to the released one.
3. Add one entry per user-visible change from these commits, describing the effect for the user — not the code. Merge with existing entries on the same topic instead of duplicating. Skip purely internal changes (refactors, tests, tooling).
4. Commit the notes separately as `docs(notes): update release notes for X.Y.Z` (or the type/scope the history already uses for it), after the code commits.

## 6. Version tag

Only when the app is versioned — the plan's header shows an `X.Y.Z` tag, or the build reads its version from tags (e.g. `git describe --tags`, or a publish step that refuses unless HEAD is exactly on an `X.Y.Z` tag). Skip this section otherwise.

1. The version is the one in the release-notes heading from step 5 (or, with no notes file, the next patch after the latest tag; ask if the changes look like a minor/major bump).
2. Follow the existing tag style shown in the header: `(annotated)` → `git tag -a X.Y.Z -m "X.Y.Z"`; lightweight otherwise.
3. Point it at the **last commit of this run** (the notes commit), so the build on HEAD gets exactly that version.
4. If the tag already exists, **never move or delete it** on your own: the version may already be published from it, local or not. Ask which new version to use and update the notes heading to match before tagging. Move an existing tag (`git tag -f -a X.Y.Z -m "X.Y.Z"`) only when the user confirms that version was not published.
5. Never push the tag on your own (`git push origin X.Y.Z` only if the user says yes to pushing the tag in step 7).

## 7. Finish: show the commits, check co-author, ask about push

1. Run `python <skill>/finish.py --since <sha from step 1>` (or `finish.py <N>`). It prints each commit (hash, subject, files), the tag on HEAD, the attribution check, the comments kept in the commits, any `console` call left, what is left in the working tree and ahead/behind against the upstream.
2. If it prints `ATTRIBUTION FOUND` (exit 1), remove the trailer before reporting — only on commits of this run that were not pushed: `git commit --amend -m "<line>"` for the last one, or rebuild the series — run it again, and say so.
3. Report, in the user's language: the commits as a list (hash, subject, files); the co-author result stated explicitly (e.g. "Sem Co-Authored-By em nenhum dos N commits (verificado)"); the branch; the screening result (nothing found, or what was found and what the user decided); the comments removed (files and count) and how many were rewritten; **every comment that stayed in the commits**, one by one, from the `COMMENTS KEPT` list: file and line, the full final text, and in a few words why it stayed — never only a count, and say "none" when the list is empty; the `console` calls removed (files and count) and any kept, one by one, with the reason (for example, the debugging or feature still open); the notes entry added; the version tag created or moved and the commit it points to; changes left uncommitted on purpose; and the ignored temporary, local or agent files.
4. **Ask whether to push** — end the report with the question, e.g. "Quer que eu dê push de `<branch>` para `origin`?" (and, if a tag was created, whether to push the tag too). Do not push before the answer. Never open a PR or merge.
5. If the user says yes: `git push origin <current-branch>` (add `-u` only when `finish.py` said there is no upstream), plus the tag if they confirmed it. Never `--force`. Report the push result.
