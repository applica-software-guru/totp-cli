"""The column views -- what the calling agent actually reads.

Plain strings, aligned columns and nothing else. rich is available and is exactly the wrong
instinct here: this output is read in terminals, pipes and CI logs, and only alignment survives
all three. The project this mirrors was bitten by rich twice -- a newline inside a JSON string,
and ``[tree]`` eaten as markup -- and both times the lesson was to hand it less, not more.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from totp_cli.accounts import AccountEntry


def accounts(entries: Sequence[AccountEntry]) -> str:
    """The stored accounts, as columns. Never a seed -- there is nothing here to truncate."""
    if not entries:
        return "no accounts stored"
    rows = [
        [
            entry.name,
            entry.issuer or "",
            str(entry.digits),
            f"{entry.period}s",
            entry.algorithm,
            _time(entry.added_at),
            entry.store,
        ]
        for entry in entries
    ]
    return _columns(rows, ["name", "issuer", "digits", "period", "algorithm", "added-at", "store"])


def skill(payload: Mapping[str, Any]) -> str:
    """What a `skill` command did, on one line: action, scope, state, path."""
    parts = [
        str(payload.get("action", "")),
        str(payload.get("scope", "")),
        str(payload.get("status", "")),
        str(payload.get("path", "")),
    ]
    return "  ".join(part for part in parts if part)


def _time(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _columns(rows: list[list[str]], headers: list[str]) -> str:
    widths = [len(head) for head in headers]
    for row in rows:
        widths = [max(width, len(cell)) for width, cell in zip(widths, row, strict=True)]
    lines = ["  ".join(head.ljust(width) for head, width in zip(headers, widths, strict=True))]
    for row in rows:
        lines.append(
            "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        )
    return "\n".join(line.rstrip() for line in lines)


__all__ = ["accounts", "skill"]
