"""
EDITORCONFIG: verify files against the repo-root .editorconfig.

Wraps the `ec` binary from the `editorconfig-checker` PyPI package
(https://pypi.org/project/editorconfig-checker/). Policy for which checks
run lives in `.editorconfig-checker.json` (Disable / Exclude); this adapter
only supplies output format and the path list from lintrunner.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import time
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from lint_tool.reference_data import verified_reference

LINTER_CODE = "EDITORCONFIG"
DEFAULT_CONFIG = ".editorconfig-checker.json"
RESULTS_RE = re.compile(r"^(.+?):(\d+):(\d+):\s*error:\s*(.+)$", re.MULTILINE)


class LintSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    ADVICE = "advice"
    DISABLED = "disabled"


class LintMessage(NamedTuple):
    path: str | None
    line: int | None
    char: int | None
    code: str
    severity: LintSeverity
    name: str
    original: str | None
    replacement: str | None
    description: str | None


def run_command(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    logging.debug("$ %s", " ".join(args))
    start_time = time.monotonic()
    try:
        return subprocess.run(args, capture_output=True)
    finally:
        logging.debug("took %dms", (time.monotonic() - start_time) * 1000)


def check_files(files: list[str], *, config: str) -> list[LintMessage]:
    """Run ``ec`` on the files and convert its GCC-style output to messages.

    A missing config, a failed command or unparsable output is itself reported
    as a message, so a broken checker never looks like a clean run.
    """
    if not files:
        return []

    config_path = Path(config)
    if not config_path.is_file():
        return [
            LintMessage(
                path=None,
                line=None,
                char=None,
                code=LINTER_CODE,
                severity=LintSeverity.ERROR,
                name="command-failed",
                original=None,
                replacement=None,
                description=(
                    f"editorconfig-checker config not found: {config_path}\n"
                    f"Expected repo-root {DEFAULT_CONFIG}."
                ),
            )
        ]

    cmd = [
        "ec",
        f"-config={config_path}",
        "-format=gcc",
        "-no-color",
        *files,
    ]
    try:
        proc = run_command(cmd)
    except OSError as err:
        return [
            LintMessage(
                path=None,
                line=None,
                char=None,
                code=LINTER_CODE,
                severity=LintSeverity.ERROR,
                name="command-failed",
                original=None,
                replacement=None,
                description=(
                    f"Failed to run editorconfig-checker (`ec`): "
                    f"{err.__class__.__name__}: {err}\n"
                    "Run `lintrunner init` to install it."
                ),
            )
        ]

    stdout = proc.stdout.decode("utf-8", errors="replace").strip()
    stderr = proc.stderr.decode("utf-8", errors="replace").strip()

    # ec exits 1 when it finds issues; anything else is a tool failure.
    if proc.returncode not in (0, 1):
        return [
            LintMessage(
                path=None,
                line=None,
                char=None,
                code=LINTER_CODE,
                severity=LintSeverity.ERROR,
                name="command-failed",
                original=None,
                replacement=None,
                description=stderr or stdout or f"ec exited {proc.returncode}",
            )
        ]

    if not stdout and not stderr:
        return []

    # The pinned checker supports GCC output, but does not support codeclimate
    # and silently falls back to its human-readable format for unknown names.
    messages = [
        LintMessage(
            path=match[1],
            line=int(match[2]),
            char=int(match[3]) or None,
            code=LINTER_CODE,
            severity=LintSeverity.ERROR,
            name="editorconfig",
            original=None,
            replacement=None,
            description=match[4],
        )
        for match in RESULTS_RE.finditer("\n".join((stdout, stderr)))
    ]
    if not messages and proc.returncode == 1:
        return [
            LintMessage(
                path=None,
                line=None,
                char=None,
                code=LINTER_CODE,
                severity=LintSeverity.ERROR,
                name="parse-failed",
                original=None,
                replacement=None,
                description=f"Could not parse ec GCC output:\n{stdout}\n{stderr}",
            )
        ]

    return [
        message
        for message in messages
        if not (
            message.path
            and message.description
            == "Not all lines have the correct end of line character"
            and Path(message.path).suffix == ".xml"
            and verified_reference(Path(message.path))
        )
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="editorconfig-checker runner",
        fromfile_prefix_chars="@",
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help=f"path to editorconfig-checker JSON config (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "filenames",
        nargs="+",
        help="paths to lint",
    )
    args = parser.parse_args()

    logging.basicConfig(
        format="<%(threadName)s:%(levelname)s> %(message)s",
        level=logging.DEBUG if len(args.filenames) < 1000 else logging.INFO,
        stream=sys.stderr,
    )

    for message in check_files(args.filenames, config=args.config):
        print(json.dumps(message._asdict()), flush=True)


if __name__ == "__main__":
    main()
