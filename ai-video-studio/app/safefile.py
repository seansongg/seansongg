"""JSON settings files written whole or not at all, and read without mistaking a damaged file for an empty one.

The rules (policy.json), the budgets (budget.json) and the sign-offs (approvals.json) were written in place: a reader
in between saw a half-written or empty file and took it as "no rules" (everything allowed), "no limits", or "no
sign-offs" (every client link gone, and the next save wiped them) (2026-12-11). A save now goes to a temporary file
that replaces the old one in one step, and a file that exists but can't be read is an error, not an empty dict.
"""
import json
import os
import tempfile
from pathlib import Path


class Unreadable(RuntimeError):
    """The file is there but damaged: callers fail closed instead of treating it as empty."""


def read(path: Path, default):
    try:
        text = Path(path).read_text()
    except FileNotFoundError:
        return default
    try:
        return json.loads(text)
    except ValueError as e:
        raise Unreadable(f"{Path(path).name} is damaged and can't be read; fix or remove it (an admin).") from e


def write(path: Path, data, **dump) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, **dump)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
