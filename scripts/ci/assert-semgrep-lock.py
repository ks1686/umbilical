#!/usr/bin/env python3
"""Fail if the Semgrep lock pins a known-vulnerable version again.

Also checks that renovate.json updates GitHub Actions and nothing else.
Renovate cannot resolve the locally rebuilt semgrep wheel in
/requirements, so those bumps stay manual.

Usage:
  python3 scripts/ci/assert-semgrep-lock.py
  python3 scripts/ci/assert-semgrep-lock.py --installed
  python3 scripts/ci/assert-semgrep-lock.py --self-test
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "requirements" / "semgrep.txt"
RENOVATE = ROOT / "renovate.json"

# Floors that close the open (and previously open) Semgrep-lock advisories.
FLOORS = {
    "mcp": (1, 30, 0),
    "opentelemetry-api": (1, 45, 2),
    "wcmatch": (13, 0, 0),
}

PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)==(\S+)")


def normalize_name(name: str) -> str:
    return name.lower().replace("_", "-")


def release_tuple(version: str) -> tuple[int, ...]:
    release = re.split(r"[^\d.]", version, maxsplit=1)[0]
    parts = tuple(int(part) for part in release.split(".") if part)
    if not parts:
        raise ValueError(f"cannot parse version {version!r}")
    return parts


def cmp_tuples(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    width = max(len(left), len(right))
    padded_left = left + (0,) * (width - len(left))
    padded_right = right + (0,) * (width - len(right))
    if padded_left < padded_right:
        return -1
    if padded_left > padded_right:
        return 1
    return 0


def parse_lock(text: str) -> dict[str, str]:
    pins: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "--")):
            continue
        match = PIN_RE.match(line)
        if not match:
            continue
        pins[normalize_name(match.group(1))] = match.group(2).rstrip("\\").strip()
    return pins


def check_pins(pins: dict[str, str], source: str) -> None:
    missing = [name for name in FLOORS if name not in pins]
    if missing:
        raise SystemExit(f"{source} is missing pins: {', '.join(missing)}")
    problems: list[str] = []
    for name, floor in FLOORS.items():
        current = pins[name]
        if cmp_tuples(release_tuple(current), floor) < 0:
            pretty = ".".join(str(part) for part in floor)
            problems.append(f"{name}=={current} is below {pretty}")
    if problems:
        raise SystemExit(f"{source} has vulnerable pins: {'; '.join(problems)}")


def check_renovate(text: str, source: str) -> None:
    config = json.loads(text)
    if config.get("enabledManagers") != ["github-actions"]:
        raise SystemExit(f"{source} must enable the github-actions manager and no other")
    if config.get("enabled") is False:
        raise SystemExit(f"{source} must not turn Renovate off")


def check_installed() -> None:
    pins = {
        name: importlib.metadata.version(name)
        for name in FLOORS
    }
    check_pins(pins, "installed environment")


def self_test() -> None:
    vulnerable = """
opentelemetry-api==1.45.1 \\
    --hash=sha256:00
wcmatch==8.5.2 \\
    --hash=sha256:01
mcp==1.30.0 \\
    --hash=sha256:02
"""
    pins = parse_lock(vulnerable)
    if pins != {
        "opentelemetry-api": "1.45.1",
        "wcmatch": "8.5.2",
        "mcp": "1.30.0",
    }:
        raise SystemExit(f"self-test parse_lock failed: {pins}")
    try:
        check_pins(pins, "fixture")
    except SystemExit as exc:
        message = str(exc)
        if "opentelemetry-api==1.45.1" not in message or "wcmatch==8.5.2" not in message:
            raise SystemExit(f"self-test missed a vulnerable pin: {message}") from exc
        if "mcp" in message:
            raise SystemExit(f"self-test flagged a safe mcp pin: {message}") from exc
    else:
        raise SystemExit("self-test expected check_pins to fail on 1.45.1 and 8.5.2")

    safe = parse_lock(
        "opentelemetry-api==1.45.2\nwcmatch==13.0.2\nmcp==1.30.0\n"
    )
    check_pins(safe, "fixture")

    check_renovate('{"enabledManagers": ["github-actions"]}', "fixture")
    for bad in (
        "{}",
        '{"enabledManagers": ["github-actions", "pip_requirements"]}',
        '{"enabledManagers": ["github-actions"], "enabled": false}',
    ):
        try:
            check_renovate(bad, "fixture")
        except SystemExit:
            continue
        raise SystemExit(f"self-test expected the Renovate check to fail on {bad}")

    print("assert-semgrep-lock self-test passed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--installed", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        if not args.installed and not LOCK.exists():
            return
    if not LOCK.is_file():
        raise SystemExit(f"missing lock file {LOCK}")
    if not RENOVATE.is_file():
        raise SystemExit(f"missing {RENOVATE}")
    check_pins(parse_lock(LOCK.read_text()), str(LOCK.relative_to(ROOT)))
    check_renovate(RENOVATE.read_text(), str(RENOVATE.relative_to(ROOT)))
    if args.installed:
        check_installed()
    print("assert-semgrep-lock: ok")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"assert-semgrep-lock: {exc}", file=sys.stderr)
        raise
