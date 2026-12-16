# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Install and verify the shared linting policy without touching source code."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Optional, Sequence

import tomlkit

from lint_tool.reference_data import check_pins
from tomlkit.exceptions import ParseError as TOMLParseError
from tomlkit.items import Table

PROFILE = files("lint_tool").joinpath("profiles/logging")
MANAGED_TOOLS = (
    "ruff",
    "codespell",
    "black",
    "isort",
    "usort",
    "mypy",
    "pyrefly",
    "flake8",
)
# These can silently supersede the policy in pyproject.toml or mypy.ini.
CONFLICTING_FILES = (
    "ruff.toml",
    ".ruff.toml",
    ".isort.cfg",
    ".mypy.ini",
    ".lintrunner.private.toml",
)


@dataclass(frozen=True)
class Finding:
    """A repository configuration that differs from the linting policy."""

    path: str
    description: str


def profile_manifest() -> dict[str, Any]:
    """Return the packaged policy's provenance and managed file list."""
    manifest: dict[str, Any] = json.loads(
        PROFILE.joinpath("manifest.json").read_text(encoding="utf-8")
    )
    return manifest


def _read(path: Path) -> str:
    # Git may check files out with CRLF on Windows; that is not policy drift.
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _safe_path(root: Path, relative: str) -> Path:
    path = root / relative
    # Never follow a file or parent symlink and overwrite something outside
    # the requested repository (or a vendored target inside it).
    for candidate in (path, *path.parents):
        if candidate == root:
            break
        if candidate.is_symlink():
            raise ValueError(f"Refusing symlink in managed path: {path}")
        if candidate != path and candidate.exists() and not candidate.is_dir():
            raise ValueError(f"Managed parent is not a directory: {candidate}")
    return path


def _project_update(root: Path) -> tuple[Path, str, list[Finding]]:
    path = _safe_path(root, "pyproject.toml")
    original = _read(path) if path.exists() else ""
    document = tomlkit.parse(original)
    reference = tomlkit.parse(
        PROFILE.joinpath("tools.toml").read_text(encoding="utf-8")
    )
    tool = document.get("tool")
    if tool is None:
        tool = tomlkit.table()
        document["tool"] = tool
    if not isinstance(tool, Table):
        raise ValueError(f"{path}: tool must be a TOML table")
    expected = reference.get("tool")
    if not isinstance(expected, Table):
        raise ValueError("Packaged tool policy must be a TOML table")
    findings = []
    for name in MANAGED_TOOLS:
        if tool.get(name) != expected.get(name):
            findings.append(
                Finding(str(path), f"[tool.{name}] differs from the linting policy")
            )
            if name in tool:
                del tool[name]
            if name in expected:
                tool[name] = expected[name]
    # Dependency/import names are repository metadata, not lint-policy knobs.
    # They are intentionally preserved, as are project/build/pytest settings.
    return path, tomlkit.dumps(document), findings


def check(root: Path) -> list[Finding]:
    """Check all policy files, tool settings, and conflicting root configs."""
    root = root.resolve()
    if not root.is_dir():
        return [Finding(str(root), "Repository directory does not exist")]
    findings = []
    try:
        for name in profile_manifest()["files"]:
            path = _safe_path(root, name)
            expected = PROFILE.joinpath(name).read_text(encoding="utf-8")
            if not path.is_file():
                findings.append(Finding(str(path), "Missing linting policy file"))
            elif _read(path) != expected:
                findings.append(
                    Finding(str(path), "File differs from the linting policy")
                )
        findings.extend(_project_update(root)[2])
        findings.extend(
            Finding(str(path), "Reference SHA-256 mismatch")
            for path in check_pins(root)
        )
        for name in CONFLICTING_FILES:
            path = _safe_path(root, name)
            if path.exists():
                findings.append(
                    Finding(str(path), "Conflicting local lint configuration")
                )
    except (OSError, ValueError, TOMLParseError) as error:
        findings.append(Finding(str(root), str(error)))
    return findings


def sync(root: Path, *, dry_run: bool = False) -> list[Finding]:
    """Apply the policy, preserving packaging metadata and unrelated files.

    Validate all destinations and TOML before writing any file. Repeated syncs
    are idempotent. Use version control to review/revert policy updates.
    """
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"Repository directory does not exist: {root}")
    project, project_text, _ = _project_update(root)
    updates = [(project, project_text)]
    for name in profile_manifest()["files"]:
        updates.append(
            (
                _safe_path(root, name),
                PROFILE.joinpath(name).read_text(encoding="utf-8"),
            )
        )
    conflicts = [_safe_path(root, name) for name in CONFLICTING_FILES]
    for path, _ in updates:
        if path.exists() and not path.is_file():
            raise ValueError(f"Managed path is not a file: {path}")
    for path in conflicts:
        if path.exists() and not path.is_file():
            raise ValueError(f"Conflicting path is not a file: {path}")
    findings = check(root)
    if not dry_run:
        for path, content in updates:
            if not path.exists() or _read(path) != content:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("w", encoding="utf-8", newline="\n") as stream:
                    stream.write(content)
        for path in conflicts:
            if path.exists():
                path.unlink()
    return findings


def lintrunner_command() -> list[str]:
    """Return the command that runs lintrunner with only the shared policy."""
    return [
        shutil.which("lintrunner") or "lintrunner",
        # One token: a separate value would let lintrunner read a following
        # subcommand such as `init` as a second config file.
        "--configs=.lintrunner.toml",
    ]


def lintrunner_environment(root: Path) -> dict[str, str]:
    """Return an environment in which adapters use this interpreter's tools."""
    return {
        **os.environ,
        "LINTRUNNER_HOST_ROOT": str(root.resolve()),
        "PATH": str(Path(sys.executable).parent)
        + os.pathsep
        + os.environ.get("PATH", ""),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run policy checks or explicitly synchronize one or more repositories."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("check", "sync", "run"))
    parser.add_argument("roots", nargs="*", type=Path, default=[Path.cwd()])
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview sync without writing"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable findings"
    )
    arguments = list(sys.argv[1:] if argv is None else argv)
    lint_args = []
    if "--" in arguments:
        separator = arguments.index("--")
        lint_args = arguments[separator + 1 :]
        arguments = arguments[:separator]
    args = parser.parse_args(arguments)
    if lint_args and args.action != "run":
        parser.error("unrecognized arguments: " + " ".join(lint_args))
    if args.dry_run and args.action != "sync":
        parser.error("--dry-run is only valid with sync")
    results: list[dict[str, Any]] = []
    failed = False
    for root in args.roots or [Path.cwd()]:
        try:
            findings = (
                sync(root, dry_run=args.dry_run)
                if args.action == "sync"
                else check(root)
            )
        except (OSError, ValueError, TOMLParseError) as error:
            findings = [Finding(str(root), str(error))]
            failed = True
        if args.action != "sync" or args.dry_run:
            failed = failed or bool(findings)
        results.extend(asdict(finding) for finding in findings)
        if not args.json:
            for finding in findings:
                print(f"{finding.path}: {finding.description}")
            if not findings or (
                args.action == "sync" and not args.dry_run and not failed
            ):
                state = "synchronized" if args.action == "sync" else "OK"
                print(f"{root}: Linting policy {state}")
    if args.json:
        print(json.dumps(results))
    if failed:
        return 1
    if args.action == "run":
        for root in args.roots or [Path.cwd()]:
            try:
                result = subprocess.run(
                    [*lintrunner_command(), *lint_args],
                    cwd=root,
                    env=lintrunner_environment(root),
                    check=False,
                )
            except OSError as error:
                print(str(error), file=sys.stderr)
                return 1
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
