from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from underwriting_intake.assess import assess_pack
from underwriting_intake.checklist import load_checklist

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.fixture()
def checklist():
    return load_checklist(EXAMPLES / "checklist.yaml")


@pytest.fixture()
def packs(tmp_path: Path) -> Path:
    """A writable copy of the example submission packs."""
    dest = tmp_path / "submissions"
    shutil.copytree(EXAMPLES / "submissions", dest)
    return dest


@pytest.fixture()
def case_of(checklist):
    def _case(pack_id: str, root: Path = EXAMPLES / "submissions"):
        return assess_pack(root / pack_id, checklist)

    return _case


class Clock:
    def __init__(self):
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"2026-11-20T09:{self.n:02d}:00Z"


@pytest.fixture()
def clock():
    return Clock()
