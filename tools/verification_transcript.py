#!/usr/bin/env python3
"""Regenerate the verification transcripts in docs/ from the current tree.

Every command is run here rather than pasted, and every path is printed
relative to the repository, so a reader on another machine reproduces the same
file byte for byte. Run it from anywhere:

    python3 tools/verification_transcript.py

Writes docs/verification-<date>.txt and docs/regress-<date>.txt, then prints
the paths. Nothing outside docs/ is touched.
"""
from __future__ import annotations

import datetime as dt
import platform
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
DATE = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
STAMP = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(*cmd: str) -> str:
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    return r.stdout + r.stderr


def git(*args: str) -> str:
    return run("git", *args)


def header(title: str) -> list[str]:
    return [
        f"gpu-breakeven -- {title}",
        f"generated: {STAMP} on {platform.node()} ({platform.system()} {platform.release()})",
        f"python:   {platform.python_version()}",
        "repo:     .  (paths below are relative to the repository root)",
        "",
    ]


def section(name: str, body: str) -> list[str]:
    body = body.rstrip("\n")
    return [f"=== {name} ===", body, ""]


def verification() -> str:
    lines = header("verification transcript")
    lines += section("git log --oneline", git("log", "--oneline"))
    lines += section("git status --short (empty means clean)", git("status", "--short"))
    lines += section("git remote -v (empty: nothing pushed)", git("remote", "-v"))
    lines += section("tracked files", git("ls-files"))
    lines += section("python3 -m unittest discover -s tests -t .", run(
        sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."))
    for name, cmd in (
        ("make regress", ("make", "regress")),
        ("make regress --all (supplementary checks)", ("make", "regress-all")),
        ("make report", ("make", "report")),
        ("make sensitivity", ("make", "sensitivity")),
        ("make calc-power", ("make", "calc-power")),
        ("make per-token", ("make", "per-token")),
        ("make dump --drift", ("make", "dump")),
    ):
        lines += section(name, run(*cmd))
    lines += section("regress exit code with a moved default (must be non-zero)", drift_check())
    return "\n".join(lines).rstrip() + "\n"


def drift_check() -> str:
    """Perturb a default in a copy and confirm the ledger fails."""
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp) / "drift"
        shutil.copytree(REPO, dst, ignore=shutil.ignore_patterns(
            "__pycache__", ".git", "models", "bin", "libs"))
        toml = dst / "assumptions.toml"
        text = toml.read_text(encoding="utf-8")
        old = "[hardware.refresh_months]\nvalue = 48\n"
        if old not in text:
            return "assumptions.toml no longer carries hardware.refresh_months = 48; update this check"
        toml.write_text(text.replace(
            old, "[hardware.refresh_months]\nvalue = 36\n", 1), encoding="utf-8")
        r = subprocess.run(["make", "regress"], cwd=dst, capture_output=True, text=True)
        failures = [ln for ln in (r.stdout + r.stderr).splitlines() if "FAIL" in ln or "Error" in ln]
        return f"$ make regress   # after hardware.refresh_months 48 -> 36 in the copy\n" + \
               f"(exit {r.returncode})\n" + "\n".join(failures)


def regress() -> str:
    lines = header("regress transcript")
    lines += section("make regress", run("make", "regress"))
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    DOCS.mkdir(exist_ok=True)
    v = DOCS / f"verification-{DATE}.txt"
    r = DOCS / f"regress-{DATE}.txt"
    v.write_text(verification(), encoding="utf-8")
    r.write_text(regress(), encoding="utf-8")
    print(f"wrote {v.relative_to(REPO)}")
    print(f"wrote {r.relative_to(REPO)}")
