"""Compact commit plan for the uncommitted changes: what changed (no hunk bodies), which files belong
together, the order to commit them in, what to ignore, and a secrets/personal-data screen.

    python plan.py            # text plan (default)
    python plan.py --json     # the same, as JSON

Read a file's full diff only when the plan marks it AMBIGUOUS or the grouping looks wrong.
"""
import argparse
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from gitutil import base_rev, decode, git, is_binary, utf8_stdout

# ------------------------------------------------------------------ categories

# Agent and tool files: ignored even when tracked.
AGENT_RE = re.compile(r"(^|/)(\.codegraph|\.cursor|\.aider[^/]*)(/|$)|(^|/)CLAUDE\.local\.md$|\.local\.json$", re.I)
# `.claude/` is committed only in repositories that are skills or plugins, and never its local parts.
CLAUDE_DIR_RE = re.compile(r"(^|/)\.claude(/|$)")
CLAUDE_LOCAL_RE = re.compile(r"(^|/)\.claude/(worktrees|projects|todos|shell-snapshots|statsig|ide)/"
                             r"|(^|/)\.claude/settings\.local\.json$")
# Temporary files, caches and build output: ignored only when untracked; a tracked file is project content.
JUNK_RE = re.compile(
    r"(^|/)(\.idea|\.vscode|node_modules|__pycache__|\.pytest_cache|"
    r"\.mypy_cache|\.ruff_cache|\.venv|venv|coverage|htmlcov|\.next|\.turbo|\.cache)(/|$)"
    r"|\.(tmp|temp|bak|orig|rej|swp|swo|patch|diff|log|pyc|pyo)$"
    r"|(^|/)(\.DS_Store|Thumbs\.db|desktop\.ini)$|~$",
    re.I,
)
BUILD_OUTPUT_RE = re.compile(r"(^|/)(dist|build|out|target|bin|obj)/", re.I)
PLAN_RE = re.compile(r"(^|/)plans?/|(^|/)([^/]*[_.-])?(plans?|planning|checkpoint|handoff)([_.-][^/]*)?\.md$", re.I)
NOTES_RE = re.compile(r"(^|/)(changelog|changes|history|notas|notes|release[-_]?notes|novidades)[^/]*\.(md|txt|rst)$", re.I)
DOC_RE = re.compile(r"(^|/)(docs?|documentation)/|\.(md|rst|adoc)$|(^|/)(readme|license|contributing|authors)[^/]*$", re.I)
TEST_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]+$|_(test|tests|spec)\.[^/.]+$|\.(test|spec)\.[^/]+$|Tests?\.[^/.]+$"
)
CI_RE = re.compile(r"(^|/)(\.github/workflows|\.gitlab-ci|\.circleci|azure-pipelines|\.husky)(/|\.|$)", re.I)
MANIFESTS = {"package.json", "cargo.toml", "pyproject.toml", "setup.py", "setup.cfg", "go.mod", "gemfile",
             "composer.json", "pom.xml", "build.gradle", "build.gradle.kts", "pubspec.yaml", "mix.exs",
             "requirements.txt", "pipfile", "deno.json"}
LOCKFILES = {"package-lock.json": "package.json", "yarn.lock": "package.json", "pnpm-lock.yaml": "package.json",
             "bun.lockb": "package.json", "cargo.lock": "cargo.toml", "poetry.lock": "pyproject.toml",
             "uv.lock": "pyproject.toml", "pipfile.lock": "pipfile", "go.sum": "go.mod", "gemfile.lock": "gemfile",
             "composer.lock": "composer.json", "pubspec.lock": "pubspec.yaml", "mix.lock": "mix.exs",
             "deno.lock": "deno.json"}
BUILD_RE = re.compile(r"(^|/)(dockerfile|docker-compose[^/]*|makefile|justfile|build\.(rs|py|sh|bat|ps1)|"
                      r"webpack[^/]*|vite\.config[^/]*|rollup\.config[^/]*|tsconfig[^/]*\.json)$", re.I)
CONFIG_RE = re.compile(r"(^|/)\.(gitignore|gitattributes|editorconfig|prettierrc[^/]*|eslintrc[^/]*|"
                       r"npmrc|nvmrc|python-version|tool-versions)$|(^|/)\.?(eslint|prettier|ruff|flake8|"
                       r"stylelint|babel|jest|vitest|pytest)[^/]*\.(json|js|cjs|mjs|toml|ini|cfg|yaml|yml)$", re.I)
SECRET_FILE_RE = re.compile(
    r"(^|/)\.env(\.[^/]*)?$|\.(pem|key|p12|pfx|keystore|jks)$|(^|/)(id_rsa|id_ed25519)(\.pub)?$"
    # Data files only: `secrets.py` or `credentials_store.ts` is code, `secrets.prod.json` is not.
    r"|(^|/)(credentials|secrets?)([_.-][^/]*)?(\.(json|ya?ml|toml|ini|txt|env|cfg|conf|properties|xml|csv))?$",
    re.I)
SECRET_CODE_RE = re.compile(r"\.(py|js|jsx|ts|tsx|mjs|cjs|rs|go|java|kt|rb|php|cs|swift|dart|c|h|cpp|hpp)$", re.I)
SKILL_MD_RE = re.compile(r"(^|/)(agents|commands)/[^/]+\.md$", re.I)

# Layer of a code file, from the base of the dependency graph (0) to the outside (UI).
LAYERS = [
    (re.compile(r"(^|/)(models?|entities|domain|schema|types?|core|data|db|database|migrations?|lib|utils?|"
                r"helpers?|common|shared|config)(/|\.|$)", re.I), 2),
    (re.compile(r"(^|/)(services?|repositor(y|ies)|api|clients?|store|state|hooks?|providers?|bridge|"
                r"features?|workers?|jobs?)(/|\.|$)", re.I), 3),
    (re.compile(r"(^|/)(ui|components?|screens?|views?|pages?|widgets?|layouts?|routes?|app|cli|cmd|"
                r"styles?|theme)(/|\.|$)", re.I), 4),
]
ORDER = {"build": 0, "ci": 1, "chore": 1, "code": 3, "test": 5, "docs": 6, "notes": 7}

# ------------------------------------------------------------------ screening

SCREEN_RES = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("token", re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
                         r"github_pat_[A-Za-z0-9_]{20,}|xox[abpors]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|"
                         r"AIza[0-9A-Za-z_-]{30,}|glpat-[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,})")),
    ("credential assignment", re.compile(
        r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\b"
        r"\s*[:=]\s*['\"]([^'\"\s$<{]{6,})['\"]")),
    ("connection string", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@[^\s'\"]+", re.I)),
    # The domain starts with a letter, so asset names like `icon@2x.png` are not e-mails.
    ("e-mail", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")),
    ("CPF", re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")),
    ("CNPJ", re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")),
    ("card number", re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b")),
    ("phone", re.compile(r"(?<![\w.])\+?\(?\d{2,3}\)?[ -]?9?\d{4}-\d{4}\b")),
    # One or two backslashes: `C:\Users\<name>` in text, `C:\\Users\\<name>` inside JSON/code string literals.
    ("user path", re.compile(r"(?i)\b[A-Z]:\\{1,2}(Users|Documents and Settings)\\{1,2}(?!<|\{|%|Public\b|Default\b)"
                             r"[^\\\s'\"]+"
                             r"|/(home|Users)/(?!<|\$|\{|runner\b|user\b|username\b)[A-Za-z0-9._-]+/")),
    ("internal IP", re.compile(r"\b(10\.\d{1,3}|192\.168|172\.(1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")),
]
FAKE_RE = re.compile(
    r"(?i)example\.(com|org|net)|@(test|example|localhost|invalid)\b|noreply|no-reply|\bxxx|000\.000\.000-00|"
    r"00\.000\.000/0000-00|0000[ -]0000|1234[ -]5678|placeholder|dummy|fake|<[^>]+>|\$\{|%[A-Z_]+%|your[-_]"
)


def mask(value):
    value = value.strip()
    return value if len(value) <= 8 else f"{value[:4]}…{value[-4:]}"


def screen_lines(path, lines, own_emails):
    """lines: [(line number, text)] of added content."""
    found = []
    for number, text in lines:
        hit = _first_hit(text, own_emails)  # one finding per line: the most severe kind
        if hit:
            found.append({"file": path, "line": number, "kind": hit[0], "value": mask(hit[1])})
    return found


def _first_hit(text, own_emails):
    for kind, regex in SCREEN_RES:
        for match in regex.finditer(text):
            value = match.group(0)
            if FAKE_RE.search(value) or (kind == "e-mail" and value.lower() in own_emails):
                continue
            if kind == "credential assignment" and FAKE_RE.search(match.group(2)):
                continue
            return kind, value
    return None


# ------------------------------------------------------------------ git data

def status_entries():
    """[(index status, worktree status, path, old path)] including untracked files."""
    raw = git("status", "--porcelain=v1", "-z", "--untracked-files=all")
    parts, out, index = raw.split("\0"), [], 0
    while index < len(parts):
        entry = parts[index]
        index += 1
        if len(entry) < 4:
            continue
        x, y, path = entry[0], entry[1], entry[3:]
        old = None
        if x in "RC" or y in "RC":
            old = parts[index]
            index += 1
        out.append((x, y, path, old))
    return out


def numstat(base):
    stats = {}
    for line in git("diff", base, "--numstat", "-M", "--").splitlines():
        added, deleted, path = line.split("\t", 2)
        if " => " in path:  # renamed: keep the new path
            path = re.sub(r"\{[^{}]* => ([^{}]*)\}", r"\1", path) if "{" in path else path.split(" => ")[1]
            path = path.replace("//", "/")
        stats[path] = ("-" if added == "-" else int(added), "-" if deleted == "-" else int(deleted))
    return stats


HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:static\s+)?"
    r"(?:fn|def|function|class|struct|enum|trait|interface|impl|type|const|func|module|mod)\s+([A-Za-z_][\w:<>]*)"
)


def diff_details(base, path):
    """Hunk contexts and added lines (with new line numbers) for a tracked file."""
    text = git("diff", base, "-U0", "--no-color", "--no-ext-diff", "--", path)
    contexts, added, line = [], [], 0
    for row in text.splitlines():
        hunk = HUNK_RE.match(row)
        if hunk:
            line = int(hunk.group(1))
            context = hunk.group(3).strip()
            # git's own hunk context, unless it is just a nearby plain line (text files, data).
            if path.lower().endswith((".md", ".markdown", ".rst", ".txt")):
                contexts.append(context.lstrip("#").strip()[:50] if context.startswith("#") else "")
            else:
                contexts.append(_def_name(context) or (context[:50] if re.search(r"[({:=]", context) else ""))
            continue
        if row.startswith("+") and not row.startswith("+++"):
            added.append((line, row[1:]))
            line += 1
            def_match = DEF_RE.match(row[1:])
            if def_match:
                contexts.append(def_match.group(1).rstrip(":"))
    return contexts, added


def _def_name(context):
    match = DEF_RE.match(context)
    return match.group(1).rstrip(":") if match else ""


def read_worktree(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return b""


# ------------------------------------------------------------------ classification

class RepoKind:
    """What the repository is: a skill/plugin repository commits `.claude/`, others never do. Skill
    folders (the folder of each SKILL.md) hold markdown that is the skill itself, not documentation."""

    def __init__(self, paths):
        skill_files = [p for p in paths if PurePosixPath(p).name.lower() == "skill.md"]
        self.is_skill_repo = os.path.isdir(".claude-plugin") or any(
            not CLAUDE_DIR_RE.search(p) for p in skill_files)
        self.skill_dirs = sorted({str(PurePosixPath(p).parent) for p in skill_files}, key=len, reverse=True)

    def skill_of(self, path):
        """The skill folder holding path ("." when the repository root is the skill), or ""."""
        return next((d for d in self.skill_dirs if d == "." or path.startswith(d + "/")), "")


def category(path, tracked=True, kind=None):
    lower = path.lower()
    name = PurePosixPath(lower).name
    if SECRET_FILE_RE.search(path) and not SECRET_CODE_RE.search(path) \
            and not name.endswith((".example", ".sample", ".template", ".dist")):
        return "secret"
    if AGENT_RE.search(path):
        return "ignore"
    if CLAUDE_DIR_RE.search(path) and (kind is None or not kind.is_skill_repo or CLAUDE_LOCAL_RE.search(path)):
        return "ignore"
    if not tracked and (JUNK_RE.search(path) or BUILD_OUTPUT_RE.search(path)):
        return "ignore"
    if PLAN_RE.search(path):
        return "plan"
    if lower.endswith(".md") and kind is not None and (
            name == "skill.md" or kind.skill_of(path) not in ("", ".") or (kind.is_skill_repo and SKILL_MD_RE.search(path))):
        return "code"  # the skill's own instructions and references, committed with its scripts
    if NOTES_RE.search(path):
        return "notes"
    if TEST_RE.search(path):
        return "test"
    if DOC_RE.search(path):
        return "docs"
    if CI_RE.search(path):
        return "ci"
    if name in MANIFESTS or name in LOCKFILES or BUILD_RE.search(path):
        return "build"
    if CONFIG_RE.search(path):
        return "chore"
    return "code"


def layer(path):
    for regex, rank in LAYERS:
        if regex.search(path):
            return rank
    return 3


def test_stem(path):
    name = PurePosixPath(path).name
    stem = name.split(".")[0]
    stem = re.sub(r"^test_|_(test|tests|spec)$|Tests?$", "", stem)
    return stem.lower()


def code_stem(path):
    return PurePosixPath(path).name.split(".")[0].lower()


IMPORT_LINE_RE = re.compile(r"^\s*(import|from|use|require|#include|mod|pub mod|pub use|@import|export .* from)\b")


class Groups:
    def __init__(self, items):
        self.parent = {item: item for item in items}

    def find(self, item):
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def join(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def build_groups(files, contents, kind):
    """Union files that belong in one commit: a test with what it covers, a lockfile with its
    manifest, same-stem siblings (component + style + test), code files that import each other,
    the files of one skill, and the CI, config or orphan-test files of one change."""
    paths = [f["path"] for f in files]
    groups = Groups(paths)
    by_cat = defaultdict(list)
    for f in files:
        by_cat[f["category"]].append(f["path"])

    code = by_cat["code"]
    # Everything inside one skill folder: SKILL.md + its scripts + references.
    by_skill = defaultdict(list)
    for path in code + by_cat["test"]:
        skill = kind.skill_of(path)
        if skill:
            by_skill[skill].append(path)
    for members in by_skill.values():
        for other in members[1:]:
            groups.join(members[0], other)
    stems = defaultdict(list)
    for path in code:
        stems[code_stem(path)].append(path)
    # Same stem, same directory: Button.tsx + Button.css + Button.stories.tsx.
    for path in code:
        for other in stems[code_stem(path)]:
            if other != path and PurePosixPath(other).parent == PurePosixPath(path).parent:
                groups.join(path, other)
    # Test with the code file it covers.
    orphan_tests = defaultdict(list)
    for test in by_cat["test"]:
        stem = test_stem(test)
        for path in stems.get(stem, []):
            groups.join(test, path)
        if not stems.get(stem) and not kind.skill_of(test):
            orphan_tests[str(PurePosixPath(test).parent)].append(test)
    # Test-only changes in one folder (a helper + conftest + its test) are one `test:` commit.
    for members in orphan_tests.values():
        for other in members[1:]:
            groups.join(members[0], other)
    # CI files go together, and so do config files.
    for cat in ("ci", "chore"):
        for other in by_cat[cat][1:]:
            groups.join(by_cat[cat][0], other)
    # Lockfile with its manifest in the same directory.
    builds = by_cat["build"]
    for path in builds:
        name = PurePosixPath(path).name.lower()
        if name in LOCKFILES:
            for other in builds:
                if (PurePosixPath(other).name.lower() == LOCKFILES[name]
                        and PurePosixPath(other).parent == PurePosixPath(path).parent):
                    groups.join(path, other)
    # Code that imports another changed code file (by module stem), only for new or small stems.
    stem_set = {stem: items for stem, items in stems.items() if len(stem) >= 3}
    for path in code + by_cat["test"]:
        text = contents.get(path, "")
        import_text = "\n".join(line for line in text.splitlines() if IMPORT_LINE_RE.match(line))
        if not import_text:
            continue
        for stem, items in stem_set.items():
            if re.search(rf"(?<![\w-]){re.escape(stem)}(?![\w-])", import_text, re.I):
                for other in items:
                    if other != path and (_new(files, other) or _new(files, path)):
                        groups.join(path, other)
    docs = by_cat["docs"]
    for other in docs[1:]:
        groups.join(docs[0], other)
    return groups


def _new(files, path):
    return next(f for f in files if f["path"] == path)["status"] in ("A", "?")


def scope_of(paths, known):
    """The scope: a history scope found in the paths, else the most common meaningful folder."""
    parts = Counter()
    for path in paths:
        segments = [s.lower() for s in PurePosixPath(path).parts[:-1]]
        stem = code_stem(path)
        for known_scope in known:
            if known_scope in segments or known_scope == stem or known_scope in stem.split("_"):
                parts[known_scope] += 3
        for segment in segments:
            if segment not in ("src", "lib", "app", "pkg", "internal", "skills", "packages", "crates", "rust",
                               "python", "js", "ts", "source", "main", "java", "com", "test", "tests"):
                parts[segment] += 1
    return parts.most_common(1)[0][0] if parts else ""


def type_of(group_files):
    cats = {f["category"] for f in group_files}
    if cats == {"build"}:
        return "build"
    if cats == {"ci"}:
        return "ci"
    if cats <= {"chore"}:
        return "chore"
    if cats == {"test"}:
        return "test"
    if cats == {"docs"}:
        return "docs"
    if cats == {"notes"}:
        return "docs"
    code = [f for f in group_files if f["category"] == "code"]
    if code and all(f["status"] in ("A", "?") for f in code):
        return "feat"
    if code and all(f["status"] == "D" for f in code):
        return "refactor?"
    if code and all(f["status"] == "R" for f in code):
        return "refactor"
    return "feat|fix|refactor?"


def group_rank(group_files):
    cats = {f["category"] for f in group_files}
    if "code" in cats:
        return (ORDER["code"], min(layer(f["path"]) for f in group_files if f["category"] == "code"))
    best = min(ORDER.get(c, 3) for c in cats)
    return (best, 0)


# ------------------------------------------------------------------ repo facts

def repo_facts():
    facts = {"branch": git("branch", "--show-current", check=False).strip() or "(detached)"}
    subjects = git("log", "-40", "--format=%s", check=False).splitlines()
    scopes = Counter(m.group(1) for s in subjects for m in [re.match(r"^\w+\(([^)]+)\)!?:", s)] if m)
    facts["scopes"] = [s for s, _ in scopes.most_common(12)]
    facts["recent"] = subjects[:5]
    tags = [t for t in git("tag", "--list", "--sort=-v:refname", check=False).splitlines()
            if re.fullmatch(r"v?\d+\.\d+\.\d+", t)]
    if tags:
        kind = git("for-each-ref", "--format=%(objecttype)", f"refs/tags/{tags[0]}", check=False).strip()
        facts["latest_tag"] = f"{tags[0]} ({'annotated' if kind == 'tag' else 'lightweight'})"
        facts["head_tagged"] = tags[0] in git("tag", "--points-at", "HEAD", check=False).split()
    tracked = git("ls-files", check=False).splitlines()
    # Release notes live at the root or one folder down; deeper matches are fixtures or vendored docs.
    facts["notes_files"] = [p for p in tracked if NOTES_RE.search(p) and p.count("/") <= 1][:3]
    facts["vtex_husky"] = os.path.isfile("manifest.json") and os.path.isdir(".husky") and _is_vtex()
    return facts


def _is_vtex():
    try:
        with open("manifest.json", encoding="utf-8") as handle:
            data = json.load(handle)
        return "vendor" in data and "builders" in data
    except (OSError, ValueError):
        return False


def own_emails():
    emails = {git("config", "user.email", check=False).strip().lower()}
    emails |= {e.strip().lower() for e in git("log", "-200", "--format=%ae", check=False).splitlines()}
    return {e for e in emails if e}


# ------------------------------------------------------------------ main

def collect():
    top = git("rev-parse", "--show-toplevel").strip()
    os.chdir(top)
    base = base_rev()
    entries = status_entries()
    stats = numstat(base)
    emails = own_emails()
    staged = [path for x, _, path, _ in entries if x not in (" ", "?")]
    files, contents, screen = [], {}, []
    all_paths = git("ls-files", check=False).splitlines() + [e[2] for e in entries]
    kind = RepoKind(all_paths)
    manifests_dirs = {str(PurePosixPath(p).parent) for p in all_paths if PurePosixPath(p).name.lower() in MANIFESTS}

    for x, y, path, old in entries:
        status = "?" if x == "?" else ("D" if "D" in (x, y) else "R" if "R" in (x, y) else "A" if x == "A" else "M")
        data = read_worktree(path) if status != "D" else b""
        binary = is_binary(data)
        cat = category(path, tracked=status != "?", kind=kind)
        name = PurePosixPath(path).name.lower()
        if cat == "build" and name in LOCKFILES and status == "?" \
                and str(PurePosixPath(path).parent) not in manifests_dirs:
            cat = "ignore"  # stray lockfile where no project lives
        text = "" if binary else decode(data)
        contents[path] = text
        if status == "?":
            added_lines = list(enumerate(text.splitlines(), 1)) if not binary else []
            contexts = [m.group(1).rstrip(":") for line in text.splitlines()[:4000] for m in [DEF_RE.match(line)] if m]
            plus, minus = (len(added_lines), 0) if not binary else ("-", "-")
        elif status == "D":
            contexts, added_lines = [], []
            plus, minus = stats.get(path, (0, 0))
        else:
            contexts, added_lines = diff_details(base, path) if not binary else ([], [])
            plus, minus = stats.get(path, ("-", "-"))
        if cat != "ignore" and not binary:
            screen += screen_lines(path, added_lines, emails)
        unique_contexts = list(dict.fromkeys(c for c in contexts if c))
        files.append({
            "path": path, "old": old, "status": status, "category": cat, "plus": plus, "minus": minus,
            "binary": binary, "contexts": unique_contexts,
        })
    return files, contents, staged, screen, kind


def make_plan():
    files, contents, staged, screen, kind = collect()
    facts = repo_facts()
    facts["skill_repo"] = kind.is_skill_repo
    commit_files = [f for f in files if f["category"] not in ("ignore", "plan", "secret")]
    groups = build_groups(commit_files, contents, kind)
    clusters = defaultdict(list)
    for f in commit_files:
        clusters[groups.find(f["path"])].append(f)
    ordered = sorted(clusters.values(), key=lambda g: (group_rank(g), g[0]["path"]))
    plan_groups = []
    for group in ordered:
        kind = type_of(group)
        plan_groups.append({
            "type": kind,
            "scope": scope_of([f["path"] for f in group], facts["scopes"]),
            "needs_approval": all(f["category"] == "docs" for f in group),
            "files": group,
        })
    ambiguous = []
    for f in commit_files:
        if f["category"] in ("code", "test") and f["status"] == "M":
            if len(f["contexts"]) >= 4 and isinstance(f["plus"], int) and f["plus"] + f["minus"] >= 40:
                ambiguous.append({"file": f["path"], "why": f"{len(f['contexts'])} areas touched; may hold "
                                                            "unrelated changes"})
    return {
        "facts": facts,
        "staged": staged,
        "screen": screen,
        "groups": plan_groups,
        "ignored": [f["path"] for f in files if f["category"] == "ignore"],
        "plans": [f["path"] for f in files if f["category"] == "plan"],
        "secret_files": [f["path"] for f in files if f["category"] == "secret"],
        "ambiguous": ambiguous,
    }


def render(plan):
    facts, out = plan["facts"], []
    head = [f"branch {facts['branch']}"]
    if facts.get("latest_tag"):
        head.append(f"tag {facts['latest_tag']}{' on HEAD' if facts.get('head_tagged') else ''}")
    if facts["notes_files"]:
        head.append("notes " + ", ".join(facts["notes_files"]))
    if facts.get("skill_repo"):
        head.append("skill repo: .claude/ is committed")
    if facts["vtex_husky"]:
        head.append("VTEX+husky: commit with --no-verify")
    out.append(" | ".join(head))
    if facts["scopes"]:
        out.append("scopes: " + ", ".join(facts["scopes"]))
    if plan["staged"]:
        out.append("STAGED already (ask before changing): " + ", ".join(plan["staged"]))
    if plan["secret_files"]:
        out.append("SECRET FILES (never stage; ask): " + ", ".join(plan["secret_files"]))
    if plan["screen"]:
        out.append("SCREEN (stop and ask before committing these):")
        out += [f"  {s['file']}:{s['line']} {s['kind']}: {s['value']}" for s in plan["screen"]]
    else:
        out.append("SCREEN: nothing found")
    for number, group in enumerate(plan["groups"], 1):
        scope = f"({group['scope']})" if group["scope"] else ""
        note = "  [docs: ask before committing]" if group["needs_approval"] else ""
        out.append(f"G{number} {group['type']}{scope}{note}")
        for f in group["files"]:
            size = "binary" if f["binary"] else f"+{f['plus']}-{f['minus']}"
            where = (" " + ", ".join(f["contexts"][:6]) + (" …" if len(f["contexts"]) > 6 else "")) if f["contexts"] else ""
            moved = f" (from {f['old']})" if f["old"] else ""
            out.append(f"  {f['status']} {f['path']}{moved} {size} [{f['category']}]{where}")
    if plan["ambiguous"]:
        out.append("AMBIGUOUS (read `python stage.py list <file>` before grouping):")
        out += [f"  {a['file']}: {a['why']}" for a in plan["ambiguous"]]
    if plan["plans"]:
        out.append("PLANS (never commit unless asked for that file): " + ", ".join(plan["plans"]))
    if plan["ignored"]:
        shown = plan["ignored"][:15]
        more = f" (+{len(plan['ignored']) - 15} more)" if len(plan["ignored"]) > 15 else ""
        out.append("IGNORED (temp/local/agent): " + ", ".join(shown) + more)
    if not plan["groups"] and not plan["ignored"]:
        out.append("nothing to commit")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    args = parser.parse_args()
    utf8_stdout()
    plan = make_plan()
    print(json.dumps(plan, ensure_ascii=False, indent=1) if args.json else render(plan))


if __name__ == "__main__":
    main()
