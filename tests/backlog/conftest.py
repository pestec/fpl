"""Shared helpers: fixtures are copied to tmp_path before anything can write."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FIXTURE_DOCS = REPO / "tests" / "fixtures" / "backlog" / "docs"
REAL_DOCS = REPO / "docs"


@pytest.fixture
def fx_docs(tmp_path: Path) -> Path:
    """A writable copy of the synthetic docs tree."""
    dest = tmp_path / "fx_docs"
    shutil.copytree(FIXTURE_DOCS, dest)
    return dest


@pytest.fixture
def real_docs(tmp_path: Path) -> Path:
    """A writable copy of the real docs tree (the test can never touch the original)."""
    dest = tmp_path / "real_docs"
    shutil.copytree(REAL_DOCS, dest)
    return dest
