# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Regression tests for the installed lintrunner version check."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from lint_tool.adapters import lintrunner_version_linter


def _messages(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], output: bytes
) -> list[dict[str, Any]]:
    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, 0, output, b"")

    monkeypatch.setattr(subprocess, "run", run)
    lintrunner_version_linter.main()
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


@pytest.mark.parametrize("version", ["0.10.7", "0.12.7", "1.0.0"])
def test_supported_version_has_no_findings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], version: str
) -> None:
    assert _messages(monkeypatch, capsys, f"lintrunner {version}\n".encode()) == []


def test_old_version_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    messages = _messages(monkeypatch, capsys, b"lintrunner 0.9.2\n")
    assert [message["severity"] for message in messages] == ["advice"]
    assert "v0.9.2" in messages[0]["description"]


def test_unknown_version_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    messages = _messages(monkeypatch, capsys, b"unexpected\n")
    assert [message["name"] for message in messages] == ["command-failed"]
    assert messages[0]["severity"] == "error"


def test_missing_lintrunner_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("lintrunner")

    monkeypatch.setattr(subprocess, "run", missing)
    lintrunner_version_linter.main()
    messages = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [message["name"] for message in messages] == ["command-failed"]
    assert messages[0]["severity"] == "error"
