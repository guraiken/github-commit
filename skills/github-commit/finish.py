"""Report for the commits of this run: hash, subject and files of each, the attribution-trailer check,
the comments kept in them, any debug console call left, what is left in the working tree, and where the branch stands against its upstream.

    python finish.py 3                 # the last 3 commits
    python finish.py --since <sha>     # every commit after <sha> (the HEAD before the run)

Exits with 1 when a commit carries Co-Authored-By or "Generated with".
"""
import argparse
import re
import sys

from comments import collect, print_report
from gitutil import EMPTY_TREE, git, utf8_stdout

TRAILER_RE = re.compile(r"(?im)^\s*(co-authored-by|generated with)\b.*$|🤖")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("count", nargs="?", type=int, help="number of commits of this run")
    parser.add_argument("--since", help="the HEAD before the run")
    args = parser.parse_args()
    utf8_stdout()
    if args.since:
        span = [f"{args.since}..HEAD"]
    elif args.count:
        span = [f"-n{args.count}", "HEAD"]
    else:
        sys.exit("give the number of commits or --since <sha>")

    shas = git("rev-list", "--reverse", *span).split()
    branch = git("branch", "--show-current", check=False).strip() or "(detached)"
    print(f"{len(shas)} commit(s) on {branch}:")
    flagged = []
    for sha in shas:
        subject = git("log", "-1", "--format=%h %s", sha).strip()
        body = git("log", "-1", "--format=%B", sha)
        files = git("show", "--format=", "--name-status", "-M", sha).strip().splitlines()
        print(f"- {subject}")
        for row in files:
            parts = row.split("\t")
            print(f"    {parts[0][0]} {' -> '.join(parts[1:])}")
        if TRAILER_RE.search(body):
            flagged.append(subject)
    tags = git("tag", "--points-at", "HEAD", check=False).split()
    if tags:
        print(f"tag on HEAD: {', '.join(tags)}")
    if flagged:
        print("ATTRIBUTION FOUND (remove before reporting): " + "; ".join(flagged))
    else:
        print(f"no Co-Authored-By / Generated with in the {len(shas)} commit(s) (checked)")
    if shas:
        parent = git("rev-parse", "--verify", "-q", f"{shas[0]}^", check=False).strip()
        print_report(*collect(args.since or parent or EMPTY_TREE, "HEAD"),
                     "COMMENTS KEPT in the commits (list all in the report)",
                     "CONSOLE CALLS left in the commits (give the reason for each)")
    left = git("status", "--short", check=False).rstrip()
    print("left in the working tree:\n" + left if left else "working tree clean")
    upstream = git("rev-parse", "--abbrev-ref", "@{upstream}", check=False).strip()
    if upstream:
        ahead, behind = git("rev-list", "--left-right", "--count", f"HEAD...{upstream}").split()
        print(f"vs {upstream}: {ahead} ahead, {behind} behind")
    else:
        print("no upstream: first push needs `git push -u origin " + branch + "`")
    sys.exit(1 if flagged else 0)


if __name__ == "__main__":
    main()
