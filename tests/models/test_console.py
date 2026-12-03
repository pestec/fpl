"""`utf8_stdout`: CLI streams switched to UTF-8 only when needed (T6c item 4)."""

from __future__ import annotations

import io
import sys

from fpl_intel.models.console import utf8_stdout

BOX = "┌─┐ ≤ −"  # polars borders, <=, minus: none is in cp1252


def _console(encoding: str) -> tuple[io.BytesIO, io.TextIOWrapper]:
    raw = io.BytesIO()
    return raw, io.TextIOWrapper(raw, encoding=encoding, errors="strict")


def test_cp1252_streams_switch_to_utf8(monkeypatch) -> None:
    (out_raw, out), (_, err) = _console("cp1252"), _console("cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    utf8_stdout()
    assert out.encoding == "utf-8" and err.encoding == "utf-8"
    assert out.errors == "replace"
    print(BOX)
    out.flush()
    assert out_raw.getvalue().decode("utf-8").strip() == BOX


def test_utf8_streams_are_left_alone(monkeypatch) -> None:
    _, out = _console("UTF-8")
    monkeypatch.setattr(sys, "stdout", out)
    utf8_stdout()
    assert out.encoding == "UTF-8" and out.errors == "strict"


def test_streams_without_reconfigure_are_left_alone(monkeypatch) -> None:
    class Plain:
        encoding = "cp1252"

        def write(self, s: str) -> int:
            return len(s)

    plain = Plain()
    monkeypatch.setattr(sys, "stdout", plain)
    utf8_stdout()
    assert sys.stdout is plain and plain.encoding == "cp1252"
