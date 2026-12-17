"""Shared helpers for the suite."""

from __future__ import annotations

from pathlib import Path

from gpu_breakeven.assumptions import REPO_ROOT, Assumptions

TOL = 0.005
MONEY_TOL = 0.5


def load() -> Assumptions:
    return Assumptions.load()


def repo_root() -> Path:
    return REPO_ROOT
