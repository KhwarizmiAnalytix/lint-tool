# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Ensure shared and repository spelling dictionaries reach codespell."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lint_tool.adapters import codespell_linter


def test_shared_words_and_host_dictionary_are_combined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Project vocabulary supplements Logging's identifiers without replacing it."""
    dictionary = tmp_path / "words.txt"
    dictionary.write_text("exampleword\n", encoding="utf-8")
    monkeypatch.setattr(codespell_linter, "_DICTIONARY", dictionary)
    commands: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    codespell_linter.run_codespell(tmp_path / "source.cpp")
    command = commands[0]
    assert command[command.index("--ignore-words") + 1] == str(dictionary)
    assert "thirdparty" in command[command.index("--ignore-words-list") + 1].split(",")
    assert dictionary.read_text(encoding="utf-8") == "exampleword\n"
