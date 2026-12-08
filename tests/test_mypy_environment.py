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
