# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Regression tests for reporting actionlint findings and failures."""

from __future__ import annotations

import subprocess

import pytest

from lint_tool.adapters import actionlint_linter


def _result(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: bytes, stderr: bytes
) -> list[actionlint_linter.LintMessage]:
    monkeypatch.setattr(
        actionlint_linter,
        "run_command",
        lambda command: subprocess.CompletedProcess(
            command, returncode, stdout, stderr
        ),
    )
    return actionlint_linter.check_file("actionlint", "ci.yml")


def test_clean_file_has_no_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _result(monkeypatch, 0, b"", b"") == []


def test_findings_are_not_reported_as_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    findings = _result(
        monkeypatch,
        1,
        b'ci.yml:6:23: undefined variable "foo" [expression]\n'
        b"  |\n6 |       - run: echo ${{ foo }}\n  |                       ^~~\n",
        b"",
    )
    assert [(f.line, f.char, f.name) for f in findings] == [(6, 23, "[expression]")]


@pytest.mark.parametrize("returncode", [1, 2, 3])
def test_failure_without_findings_is_not_clean(
    monkeypatch: pytest.MonkeyPatch, returncode: int
) -> None:
    """actionlint exits with 2 for bad options and 3 for fatal errors."""
    findings = _result(monkeypatch, returncode, b"", b'could not read "ci.yml"\n')
    assert len(findings) == 1
    assert findings[0].path == "ci.yml"
    assert findings[0].name == "command-failed"
    assert 'could not read "ci.yml"' in (findings[0].description or "")
