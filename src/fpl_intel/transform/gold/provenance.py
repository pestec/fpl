"""Run ids and the inputs hash (gold contract phase 2, section 1).

`inputs_hash` is the only implementation of the hash: every gold row and `gold.runs` use it.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import yaml

from fpl_intel import paths
from fpl_intel.models import config as model_config

# team.yaml keys that choose WHOSE team a run is for, not how the model behaves: never hashed
# (the run's own `team_id` argument is hashed instead).
TEAM_KEYS_EXCLUDED = ("team_id", "team_id_max")
RUN_KINDS = ("projection", "decision")


def load_params() -> dict:
    """`config/params.yaml` through the one params loader, `models.config.load_params`.

    The path is resolved on every call so a monkeypatched `paths.CONFIG_DIR` is honoured.
    """
    return model_config.load_params(paths.CONFIG_DIR / "params.yaml")


def load_rules() -> dict:
    """`config/rules.yaml` (no shared rules loader exists; read on every call)."""
    return yaml.safe_load((paths.CONFIG_DIR / "rules.yaml").read_text(encoding="utf-8"))


def load_team() -> dict:
    """`config/team.yaml` through the shared `paths.load_team_config`."""
    return paths.load_team_config()


def canonical_json(obj: Any) -> str:
    """Sorted keys, no whitespace; dates (YAML parses `2026-12-02` as a date) become ISO strings."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


def inputs_hash(
    *,
    silver: Mapping[str, str],
    params: Mapping[str, Any],
    rules: Mapping[str, Any],
    team: Mapping[str, Any],
    as_of_gw: int,
    target_gw: int,
    n_sims: int,
    seed: int,
    team_id: int | None,
) -> str:
    """sha256 hex of the canonical JSON of the run inputs (contract section 1).

    `silver` maps table name -> sha256 from `silver/_manifest.json`; `team` is the parsed
    `config/team.yaml` (`team_id` / `team_id_max` are dropped here); `team_id` is the run's team
    (None for a projection run).
    """
    payload = {
        "silver": dict(silver),
        "params": params,
        "rules": rules,
        "team": {k: v for k, v in team.items() if k not in TEAM_KEYS_EXCLUDED},
        "as_of_gw": int(as_of_gw),
        "target_gw": int(target_gw),
        "n_sims": int(n_sims),
        "seed": int(seed),
        "team_id": None if team_id is None else int(team_id),
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def new_run_id(
    kind: str, target_gw: int, team_id: int | None = None, now: datetime | None = None
) -> str:
    """`{YYYYMMDDTHHMMSSZ}-{kind}-gw{target_gw:02d}[-t{team_id}]` (UTC; `now` is injectable)."""
    if kind not in RUN_KINDS:
        raise ValueError(f"run kind must be one of {RUN_KINDS}, got {kind!r}")
    if not 1 <= int(target_gw) <= 99:
        raise ValueError(f"target_gw out of range: {target_gw!r}")
    moment = now if now is not None else datetime.now(UTC)
    if moment.tzinfo is None:
        raise ValueError("`now` must be timezone-aware")
    stamp = moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    suffix = f"-t{int(team_id)}" if team_id is not None else ""
    return f"{stamp}-{kind}-gw{int(target_gw):02d}{suffix}"


def git_commit() -> str | None:
    """HEAD commit of the repo, or None when git or the repository is unavailable."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=paths.REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sha = out.stdout.strip()
    return sha if out.returncode == 0 and len(sha) == 40 else None
