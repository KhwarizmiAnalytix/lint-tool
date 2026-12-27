# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lint_tool.adapters import mypy_linter


def test_mypy_uses_the_adapter_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = []
    monkeypatch.setattr(mypy_linter, "host_root", lambda: tmp_path)

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(mypy_linter, "run_command", run)
    for code, config in [("MYPY", "mypy.ini"), ("MYPYSTRICT", "mypy-strict.ini")]:
        assert mypy_linter.check_files(["example.py"], config, 0, code) == []
    assert all(command[:3] == [sys.executable, "-m", "mypy"] for command in commands)
    assert commands[0][3] == f"--config={tmp_path / 'mypy.ini'}"
    assert commands[1][3] == f"--config={tmp_path / 'mypy-strict.ini'}"


def test_mypy_missing_tool_reports_json_protocol_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mypy_linter, "host_root", lambda: tmp_path)

    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("missing Python")

    monkeypatch.setattr(mypy_linter, "run_command", missing)
    findings = mypy_linter.check_files(["example.py"], "mypy.ini", 0, "MYPYSTRICT")
    assert len(findings) == 1
    assert findings[0].code == "MYPYSTRICT"
    assert findings[0].name == "command-failed"


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected"),
    [
        (2, b'b/dup.py: error: Duplicate module named "dup"\n', b"", "Duplicate"),
        (2, b"", b"mypy: error: unrecognized arguments\n", "unrecognized"),
        (2, b"", b"", "exited with 2"),
        (1, b"a.py:1: error: Without an error code\n", b"", "Without an error code"),
    ],
)
def test_mypy_failure_explains_itself(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: bytes,
    stderr: bytes,
    expected: str,
) -> None:
    """mypy prints most fatal errors on stdout, not stderr."""
    monkeypatch.setattr(mypy_linter, "host_root", lambda: tmp_path)
    monkeypatch.setattr(
        mypy_linter,
        "run_command",
        lambda command, **_: subprocess.CompletedProcess(
            command, returncode, stdout, stderr
        ),
    )
    findings = mypy_linter.check_files(["a.py"], "mypy.ini", 0, "MYPY")
    assert [finding.name for finding in findings] == ["command-failed"]
    assert expected in (findings[0].description or "")
