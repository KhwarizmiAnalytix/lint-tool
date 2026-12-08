# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Regression tests for the pinned editorconfig-checker's GCC diagnostics."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lint_tool.adapters import editorconfig_checker_linter as editorconfig


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_gcc_findings_have_file_and_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stream: str
) -> None:
    """The pinned checker reports normal violations without a parse failure."""
    config = tmp_path / "checker.json"
    config.write_text("{}", encoding="utf-8")
    commands: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        output = (
            b"C:\\repo\\file.cpp:8:0: error: Wrong indent style\n\n1 errors found\n"
        )
        return subprocess.CompletedProcess(
            command,
            1,
            output if stream == "stdout" else b"",
            output if stream == "stderr" else b"",
        )

    monkeypatch.setattr(editorconfig, "run_command", run)
    findings = editorconfig.check_files(["file.cpp"], config=str(config))
    assert len(findings) == 1
    assert findings[0].path == r"C:\repo\file.cpp"
    assert findings[0].line == 8
    assert findings[0].description == "Wrong indent style"
    assert "-format=gcc" in commands[0]
    assert "-no-color" in commands[0]


def test_unparsed_failure_is_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A nonzero checker exit with unknown output remains an error."""
    config = tmp_path / "checker.json"
    config.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        editorconfig,
        "run_command",
        lambda command: subprocess.CompletedProcess(
            command, 1, b"unexpected output", b""
        ),
    )
    findings = editorconfig.check_files(["example.cpp"], config=str(config))
    assert findings[0].name == "parse-failed"
