# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest

from lint_tool.adapters import pyrefly_linter


def test_packages_come_from_the_running_interpreter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, b'{"errors": []}', b"")

    monkeypatch.setattr(pyrefly_linter, "run_command", run)
    assert pyrefly_linter.check_files("PYREFLY", "pyrefly.toml") == []
    assert f"--python-interpreter={sys.executable}" in commands[0]
