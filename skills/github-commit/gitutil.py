"""Shared git helpers for the github-commit scripts (standard library only)."""
import subprocess
import sys

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(*args, check=True, raw=False, stdin=None):
    """Run git and return stdout (str, or bytes when raw). Exits with git's message on failure."""
    result = subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        capture_output=True, input=stdin,
    )
    if check and result.returncode != 0:
        sys.stderr.write(result.stderr.decode("utf-8", "replace"))
        sys.exit(result.returncode)
    return result.stdout if raw else result.stdout.decode("utf-8", "replace")


def has_head():
    return subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], capture_output=True).returncode == 0


def base_rev():
    return "HEAD" if has_head() else EMPTY_TREE


def decode(data):
    return data.decode("utf-8", "surrogateescape")


def encode(text):
    return text.encode("utf-8", "surrogateescape")


def is_binary(data):
    return b"\0" in data[:8000]


def utf8_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
