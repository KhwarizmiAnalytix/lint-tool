# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Regression tests for reporting cmakelint findings and failures."""

from __future__ import annotations

import subprocess

import pytest

from lint_tool.adapters import cmake_linter


def _result(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: bytes, stderr: bytes
) -> list[cmake_linter.LintMessage]:
    monkeypatch.setattr(
        cmake_linter,
        "run_command",
        lambda command: subprocess.CompletedProcess(
            command, returncode, stdout, stderr
        ),
    )
    return cmake_linter.check_file("CMakeLists.txt", ".cmake-lint")


def test_clean_file_has_no_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _result(monkeypatch, 0, b"", b"Total Errors: 0\n") == []


def test_findings_are_not_reported_as_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    findings = _result(
        monkeypatch,
        1,
        b"CMakeLists.txt:3: Lines should be <= 80 characters long [linelength]\n",
        b"Total Errors: 1\n",
    )
    assert [(f.line, f.name) for f in findings] == [(3, "[linelength]")]


def test_crash_is_not_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    """A traceback exits with 1, the same status as ordinary findings."""
    findings = _result(monkeypatch, 1, b"", b"Traceback: UnicodeDecodeError\n")
    assert len(findings) == 1
    assert findings[0].path == "CMakeLists.txt"
    assert findings[0].name == "command-failed"
    assert "UnicodeDecodeError" in (findings[0].description or "")


def test_unexpected_status_is_reported_with_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    findings = _result(
        monkeypatch, -9, b"CMakeLists.txt:3: Too long [linelength]\n", b""
    )
    assert [f.name for f in findings] == ["[linelength]", "command-failed"]
    assert "-9" in (findings[1].description or "")
