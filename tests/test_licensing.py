# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lint_tool import licensing

TERMS = licensing.load_terms()
# Split so that this file does not itself look like third-party material.
NOTICE = "Copy" + "right (c) 2001 Somebody Else"
TAG = licensing.SPDX_TAG
CURRENT = f"{TAG} {TERMS.expression}"
OLD = f"{TAG} GPL-3.0-or-later OR Commercial"
BANNER = f"""/*
 * XSigma: High-Performance Computational Library
 *
 * {OLD}
 *
 * This file is part of XSigma and is licensed under a dual-license model:
 *
 * Contact: licensing@xsigma.co.uk
 * Website: https://www.xsigma.co.uk
 */

#include <a.h>
"""


def repository(tmp_path: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def read(root: Path, name: str) -> str:
    return (root / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "text",
    [
        f"// {OLD}\n\n#include <a.h>\n",
        f"/* {OLD} */\n#include <a.h>\n",
        BANNER,
        "#include <a.h>\n",
    ],
)
def test_sync_writes_one_current_header(tmp_path: Path, text: str) -> None:
    root = repository(tmp_path, {"include/a.h": text})
    licensing.sync(root)
    result = read(root, "include/a.h")
    assert result.count(TAG) == 1
    assert CURRENT in result
    assert "GPL" not in result
    assert "XSigma: High" not in result
    assert result.endswith("#include <a.h>\n")


@pytest.mark.parametrize("gap", ["", " *\n"])
def test_banner_keeps_its_description(tmp_path: Path, gap: str) -> None:
    text = (
        f"/*\n * Datetime: High-Performance Quantitative Library\n{gap} * {OLD}\n"
        " *\n * Benchmarks for cbrt.\n */\nint a;\n"
    )
    root = repository(tmp_path, {"a.cpp": "#include <b.h>\n" + text})
    licensing.sync(root)
    result = read(root, "a.cpp")
    assert result.startswith("// SPDX-FileCopyrightText:")
    assert "#include <b.h>\n/*\n * Benchmarks for cbrt.\n */\n\nint a;\n" in result
    assert "High-Performance" not in result
    assert result.count(TAG) == 1


def test_removing_a_banner_keeps_include_groups_apart(tmp_path: Path) -> None:
    root = repository(tmp_path, {"a.cpp": "#include <b.h>\n" + BANNER})
    licensing.sync(root)
    assert "#include <b.h>\n\n#include <a.h>\n" in read(root, "a.cpp")


def test_sync_is_idempotent_and_then_check_passes(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {
            "a.py": "#!/usr/bin/env python3\nprint(1)\n",
            "README.md": "# A\n\n## License\n\nGPL.\n\n## Other\n\ntext\n",
            "pyproject.toml": '[project]\nname = "a"\nlicense = "GPL-3.0-or-later"\n'
            'classifiers = ["License :: OSI Approved", "Typing :: Typed"]\n',
        },
    )
    assert any(finding.blocking for finding in licensing.check(root))
    licensing.sync(root)
    assert licensing.plan(root) == ({}, [])
    assert read(root, "a.py").startswith("#!/usr/bin/env python3\n# SPDX-")
    assert "GPL" not in read(root, "README.md")
    assert "## Other\n\ntext\n" in read(root, "README.md")
    assert TERMS.expression in read(root, "pyproject.toml")
    assert "License ::" not in read(root, "pyproject.toml")
    assert "PolyForm Noncommercial License 1.0.0" in read(root, "LICENSE")
    assert (root / "LICENSES/LicenseRef-Commercial.txt").is_file()


def test_header_fits_an_80_column_formatter_limit() -> None:
    assert len(f"# {CURRENT}") <= 80


def test_resync_after_a_year_change_keeps_one_upstream_line() -> None:
    first = licensing.apply_header("int a;\n", "//", "MIT", TERMS)
    assert licensing.apply_header(first, "//", "MIT", TERMS) == first


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    root = repository(tmp_path, {"a.h": "int a;\n"})
    licensing.sync(root, dry_run=True)
    assert read(root, "a.h") == "int a;\n"
    assert not (root / "LICENSE").exists()


@pytest.mark.parametrize(
    "text",
    [
        f"// {NOTICE}\nint a;\n",
        "// Adapted from Eigen's MatrixSquareRoot.h.\nint a;\n",
        f"// {TAG} Apache-2.0\nint a;\n",
        f"int a;\n\n// {NOTICE}\n",
    ],
)
def test_third_party_files_are_left_alone(tmp_path: Path, text: str) -> None:
    root = repository(tmp_path, {"a.h": text})
    findings = licensing.sync(root)
    assert read(root, "a.h") == text
    assert any(f.path == "a.h" and not f.blocking for f in findings)


def test_vendored_and_policy_managed_files_are_skipped(tmp_path: Path) -> None:
    names = ["ThirdParty/x/a.h", "Scripts/lint.py", "tests/golden/a.h"]
    root = repository(tmp_path, {name: "x = 1\n" for name in [*names, "builders/a.py"]})
    licensing.sync(root)
    assert all(read(root, name) == "x = 1\n" for name in names)
    assert TAG in read(root, "builders/a.py")


def test_known_upstream_keeps_its_attribution(tmp_path: Path) -> None:
    text = BANNER.replace(
        " */\n", " *\n * Portions of this code are based on VTK:\n */\n"
    )
    root = repository(tmp_path, {"a.cpp": text})
    licensing.sync(root)
    result = read(root, "a.cpp")
    assert f"// {CURRENT}\n// {TAG} BSD-3-Clause\n" in result
    assert "based on VTK" in result
    assert "dual-license model" not in result
    assert licensing.plan(root)[0] == {}


def test_repository_exceptions(tmp_path: Path) -> None:
    other = f"{NOTICE}\nBSD terms\n"
    root = repository(
        tmp_path,
        {
            ".license.toml": 'exclude = ["vtk/*"]\n'
            'appendix = ["LICENSES/other.txt"]\n'
            '[mixed]\n"half.h" = "MIT"\n',
            "LICENSE": other,
            "LICENSES/other.txt": other,
            "vtk/a.h": "int a;\n",
            "half.h": f"// {NOTICE}\nint a;\n",
        },
    )
    licensing.sync(root)
    assert read(root, "vtk/a.h") == "int a;\n"
    assert f"// {CURRENT}\n// {TAG} MIT\n" in read(root, "half.h")
    assert "Somebody Else" in read(root, "half.h")
    assert other.strip() in read(root, "LICENSE")


@pytest.mark.parametrize("other", [NOTICE, "Copy" + "right (c) Ken Martin"])
def test_third_party_license_file_is_not_overwritten(
    tmp_path: Path, other: str
) -> None:
    other += "\n"
    root = repository(tmp_path, {"LICENSE": other})
    findings = licensing.sync(root)
    assert read(root, "LICENSE") == other
    assert any(f.path == "LICENSE" and f.blocking for f in findings)


def test_hold_changes_nothing(tmp_path: Path) -> None:
    root = repository(
        tmp_path, {".license.toml": 'hold = "provenance"\n', "a.h": "int a;\n"}
    )
    findings = licensing.sync(root)
    assert read(root, "a.h") == "int a;\n"
    assert [finding.blocking for finding in findings] == [False]


def test_readme_keeps_attribution_text() -> None:
    text = "# A\n\n## License and provenance\n\nSome files are derived from VTK.\n"
    updated, review = licensing.update_readme(text, TERMS)
    assert review
    assert "derived from VTK" in updated
    assert licensing.update_readme(updated, TERMS) == (updated, False)


def test_readme_drops_our_former_license_text() -> None:
    text = (
        "## License\n\nThe above copyright notice applies. No product derived from "
        "this software may use our name.\n"
    )
    updated, review = licensing.update_readme(text, TERMS)
    assert not review
    assert "above copyright" not in updated


def test_crlf_line_endings_are_preserved(tmp_path: Path) -> None:
    root = repository(tmp_path, {})
    (root / "a.h").write_bytes(b"int a;\r\n")
    licensing.sync(root)
    assert b"\r\n" in (root / "a.h").read_bytes()
    assert b"\n" not in (root / "a.h").read_bytes().replace(b"\r\n", b"")
