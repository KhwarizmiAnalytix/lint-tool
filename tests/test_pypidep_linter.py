# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from pathlib import Path

from lint_tool.adapters.pypidep_linter import check_file


def test_requirements_accept_version_constraints_and_report_unversioned(
    tmp_path: Path,
) -> None:
    path = tmp_path / "requirements.txt"
    path.write_text(
        "# comment\npytest==8.0\ntomli>=2; python_version < '3.11'\nrequests\n"
    )
    findings = check_file(str(path))
    assert len(findings) == 1
    assert findings[0]["line"] == 4
    assert findings[0]["code"] == "PYPIDEP"


def test_project_checks_runtime_and_optional_dependencies(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        '[project]\ndependencies = ["requests", "tomli>=2"]\n'
        '[project.optional-dependencies]\ntest = ["pytest"]\n'
    )
    assert len(check_file(str(path))) == 2


def test_invalid_requirement_and_missing_file_report_errors(tmp_path: Path) -> None:
    path = tmp_path / "requirements.txt"
    assert check_file(str(path))
    path.write_text("this is not a requirement !\n")
    assert check_file(str(path))
