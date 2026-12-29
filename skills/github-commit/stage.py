"""Partial staging without `git add -p`: number a file's changes against the index, then stage only
some of them. The working tree is never touched.

    python stage.py list <file>            # numbered changes: position, size, enclosing function
    python stage.py list <file> --full     # the same with the changed lines
    python stage.py add <file> 1,3-4       # stage changes 1, 3 and 4 only (`all` stages every change)
    python stage.py check [<file> ...]     # what is staged and what is still left, per file

Numbers are relative to the index: after `add`, run `list` again before staging more of that file.
"""
import argparse
import os
import re
import sys
from difflib import SequenceMatcher

from gitutil import decode, encode, git, is_binary, utf8_stdout

DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:static\s+)?"
    r"(?:fn|def|function|class|struct|enum|trait|interface|impl|type|func|module|mod)\s+([A-Za-z_][\w:<>]*)"
)


def index_blob(path):
    """The staged content of path (bytes), or None when the path is not in the index."""
    listed = git("ls-files", "-s", "--", path, check=False).strip()
    if not listed:
        return None, None
    mode = listed.split()[0]
    return git("show", f":{path}", raw=True), mode


def worktree(path):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


def eol_converted(path):
    """True when `git add` normalizes this file's line endings (autocrlf, or a text/eol attribute):
    then CRLF vs LF is not a change. Otherwise every line keeps its own ending, and a line whose
    only change is its ending is a change of its own."""
    autocrlf = git("config", "--get", "core.autocrlf", check=False).strip().lower()
    if autocrlf in ("true", "input"):
        return True
    attrs = {}
    for line in git("check-attr", "text", "eol", "--", path, check=False).splitlines():
        parts = line.rsplit(": ", 2)  # "<path>: <attribute>: <value>"
        if len(parts) == 3:
            attrs[parts[1]] = parts[2]
    return attrs.get("text") in ("set", "auto") or attrs.get("eol") in ("lf", "crlf")


def to_lines(data, normalize):
    text = decode(data)
    return (text.replace("\r\n", "\n") if normalize else text).split("\n")


def changes(path):
    """(base lines, target lines, [opcode]) with only the non-equal opcodes numbered from 1."""
    base, mode = index_blob(path)
    target = worktree(path)
    for data in (base, target):
        if data is not None and is_binary(data):
            sys.exit(f"{path}: binary file; stage it whole with `git add` or leave it out")
    normalize = eol_converted(path)
    base_lines = to_lines(base, normalize) if base else []
    target_lines = to_lines(target, normalize) if target is not None else []
    matcher = SequenceMatcher(None, base_lines, target_lines, autojunk=False)
    ops = []
    for op in matcher.get_opcodes():
        if op[0] == "insert":
            ops += _split_insert(op, target_lines)
        elif op[0] != "equal":
            ops.append(op)
    return base_lines, target_lines, ops, mode, base, target


def _split_insert(op, lines):
    """A pure insertion (a new file, a block of new functions) split at its top-level boundaries:
    a blank line followed by an unindented line. Each block can then be staged on its own, and
    carries the blank lines above it, so staging one block alone keeps its separation."""
    _, i1, _, j1, j2 = op
    cuts = []
    for j in range(j1 + 1, j2):
        if not lines[j - 1].strip() and lines[j][:1] not in ("", " ", "\t", "}", ")", "]"):
            start = j - 1
            while start - 1 > j1 and not lines[start - 1].strip():
                start -= 1
            if not cuts or start > cuts[-1]:
                cuts.append(start)
    bounds = [j1] + cuts + [j2]
    blocks = []
    for start, end in zip(bounds, bounds[1:]):
        if blocks and not any(line.strip() for line in lines[blocks[-1][0]:blocks[-1][1]]):
            blocks[-1] = (blocks[-1][0], end)  # blank lines go with the block they separate
        else:
            blocks.append((start, end))
    if len(blocks) > 1 and not any(line.strip() for line in lines[blocks[-1][0]:blocks[-1][1]]):
        blocks[-2:] = [(blocks[-2][0], blocks[-1][1])]
    return [("insert", i1, i1, start, end) for start, end in blocks]


def enclosing(lines, at):
    for index in range(min(at, len(lines) - 1), -1, -1):
        match = DEF_RE.match(lines[index])
        if match:
            return match.group(1).rstrip(":")
    return ""


def cmd_list(path, full):
    base_lines, target_lines, ops, _, base, target = changes(path)
    if target is None:
        print(f"{path}: deleted in the working tree; `add {path} all` stages the deletion")
        return
    if base is None:
        count = len(target_lines) - (1 if target_lines and target_lines[-1] == "" else 0)
        print(f"{path}: not in the index (new file, {count} lines)")
    if not ops:
        print(f"{path}: nothing left to stage")
        return
    for number, (tag, i1, i2, j1, j2) in enumerate(ops, 1):
        # Label from the first non-blank changed line, so a block opening with `def b` is "in b".
        anchor = next((k for k in range(j1, j2) if target_lines[k].strip()), j1)
        where = enclosing(target_lines, anchor) or enclosing(base_lines, i1)
        size = f"-{i2 - i1} +{j2 - j1}"
        first = next((line.strip() for line in target_lines[j1:j2] if line.strip()), "") or \
            next((line.strip() for line in base_lines[i1:i2] if line.strip()), "")
        print(f"#{number} line {j1 + 1} {size}{f' in {where}' if where else ''} | {first[:90]}")
        if full:
            for line in base_lines[i1:i2]:
                print(f"    -{line}")
            for line in target_lines[j1:j2]:
                print(f"    +{line}")


def parse_ids(spec, count):
    if spec == "all":
        return set(range(1, count + 1))
    chosen = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            low, high = part.split("-", 1)
            chosen.update(range(int(low), int(high) + 1))
        else:
            chosen.add(int(part))
    bad = sorted(n for n in chosen if not 1 <= n <= count)
    if bad:
        sys.exit(f"no change numbered {bad}; the file has {count} (run `list` again)")
    return chosen


def cmd_add(path, spec):
    base_lines, target_lines, ops, mode, base, target = changes(path)
    if not ops:
        print(f"{path}: nothing left to stage")
        return
    chosen = parse_ids(spec, len(ops))
    if target is None:  # deleted file: only the whole deletion makes sense
        if chosen != set(range(1, len(ops) + 1)):
            sys.exit(f"{path} is deleted in the working tree: stage it with `all` or leave it out")
        git("rm", "--cached", "-q", "--", path)
        print(f"staged deletion of {path}")
        return
    result, cursor = [], 0
    for number, (tag, i1, i2, j1, j2) in enumerate(ops, 1):
        result += base_lines[cursor:i1]
        result += target_lines[j1:j2] if number in chosen else base_lines[i1:i2]
        cursor = i2
    result += base_lines[cursor:]
    # Lines carry their own "\r" when endings are not normalized; when they are, the result is LF
    # like the index, and --path runs the same clean filter as `git add`.
    text = "\n".join(result)
    sha =git("hash-object", "-w", "--stdin", f"--path={path}", stdin=encode(text)).strip()
    if mode is None:
        mode = "100755" if os.access(path, os.X_OK) and os.name != "nt" else "100644"
    git("update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")
    left = len(ops) - len(chosen)
    print(f"staged {len(chosen)} of {len(ops)} change(s) in {path}" + (f"; {left} left" if left else ""))


def numstat(*args):
    # -z keeps paths unquoted; --no-renames reports a rename as its two paths, so either matches.
    out = {}
    for row in git("diff", *args, "--numstat", "-z", "--no-renames", "--", check=False).split("\0"):
        if row.count("\t") >= 2:
            added, deleted, path = row.split("\t", 2)
            out[path] = f"+{added}-{deleted}"
    return out


def cmd_check(paths):
    staged = numstat("--cached")
    left = numstat()
    untracked = git("ls-files", "--others", "--exclude-standard", check=False).splitlines()
    wanted = set(paths) if paths else None
    pick = (lambda p: p in wanted) if wanted else (lambda p: True)
    rows = [f"staged {p} {s}" for p, s in staged.items() if pick(p)]
    rows += [f"left   {p} {s}" for p, s in left.items() if pick(p)]
    rows += [f"left   {p} (untracked)" for p in untracked if pick(p)]
    print("\n".join(rows) if rows else "clean: nothing staged and nothing left")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("file")
    listing.add_argument("--full", action="store_true")
    adding = sub.add_parser("add")
    adding.add_argument("file")
    adding.add_argument("ids", help="1,3-4 or all")
    checking = sub.add_parser("check")
    checking.add_argument("files", nargs="*")
    args = parser.parse_args()
    utf8_stdout()
    top = os.path.abspath(git("rev-parse", "--show-toplevel").strip())
    # Paths may be given from a subfolder; git paths are relative to the repository root.
    to_repo = lambda p: os.path.relpath(os.path.abspath(p), top).replace(os.sep, "/")  # noqa: E731
    files = [to_repo(p) for p in (args.files if args.cmd == "check" else [args.file])]
    os.chdir(top)
    if args.cmd == "list":
        cmd_list(files[0], args.full)
    elif args.cmd == "add":
        cmd_add(files[0], args.ids)
    else:
        cmd_check(files)


if __name__ == "__main__":
    main()
