"""Console output for the CLI entry points (`make repro`, `make holdout`).

A Windows console, or a pipe under `make`, can give Python a cp1252 stdout, and polars' table
borders (box-drawing characters) are not in cp1252: printing raised `UnicodeEncodeError`.
`utf8_stdout` is called at the start of each CLI `main` only; library code never touches streams.
"""

from __future__ import annotations

import sys


def _is_utf8(encoding: str | None) -> bool:
    return (encoding or "").lower().replace("-", "").replace("_", "") == "utf8"


def utf8_stdout() -> None:
    """Switch `sys.stdout` and `sys.stderr` to UTF-8 (unencodable characters replaced) when they
    use another encoding and support `reconfigure`; otherwise leave them as they are."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None and not _is_utf8(getattr(stream, "encoding", None)):
            reconfigure(encoding="utf-8", errors="replace")
