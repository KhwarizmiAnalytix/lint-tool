# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("isort")
pytest.importorskip("usort")
pyfmt_linter = pytest.importorskip("lint_tool.adapters.pyfmt_linter")


@pytest.fixture
def module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(pyfmt_linter, "REPO_ROOT", tmp_path)
    path = tmp_path / "module.py"
    path.touch()  # isort skips files that do not exist.
    return path


@pytest.mark.parametrize("marker", ["usort: skip", "usort:skip", "isort: split"])
def test_markers_are_kept_as_written(module: Path, marker: str) -> None:
    source = f"import b  # {marker}\nimport a\n"
    assert pyfmt_linter.run_isort(source, module) == source


def test_marker_text_in_code_is_unchanged(module: Path) -> None:
    source = 'import a  # usort: skip\n\nx = "# isort: split"\ny = "# usort: skip"\n'
    assert pyfmt_linter.run_isort(source, module) == source


def test_imports_are_still_sorted(module: Path) -> None:
    result = pyfmt_linter.run_isort("import b\nimport a\n", module)
    assert result == "import a\nimport b\n"
