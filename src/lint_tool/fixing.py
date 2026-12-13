# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Fix the lint findings that can be repaired without changing behavior.

Each repository is synchronized with the shared policy, formatted, and linted
again. Findings that need a decision are reported, never suppressed. Nothing is
committed: review the resulting git diff.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Optional, Sequence

import tomlkit

from lint_tool import policy
from tomlkit.exceptions import ParseError as TOMLParseError

# Linters whose patches only change layout. TABS is deliberately absent: its
# patch replaces every tab, including separators in data and string literals.
FORMATTERS = ("CLANGFORMAT", "CMAKEFORMAT", "NEWLINE", "PYFMT", "RUFF", "SPACES")
# Files whose exact bytes are the point: reference data and expected output.
PROTECTED_DIRECTORIES = {
    "fixtures",
    "golden",
    "goldens",
    "reference",
    "snapshots",
    "testdata",
}
PROTECTED_SUFFIXES = {".csv", ".diff", ".log", ".patch", ".snap", ".tsv", ".xml"}
# One formatter's output can be another's input, so repeat until stable.
MAX_PASSES = 5
COMMAND_FAILED = "command-failed"
# Binaries downloaded by `lintrunner init`; not every repository ignores them.
BINARIES = ".lintbin"


@dataclass
class Report:
    """What was changed in one repository and what still needs attention."""

    path: str
    changed: list[str] = field(default_factory=list)
    before: dict[str, int] = field(default_factory=dict)
    after: dict[str, int] = field(default_factory=dict)
    failed_tools: list[str] = field(default_factory=list)
    remaining: list[dict[str, Any]] = field(default_factory=list)
    diff: str = ""
    error: Optional[str] = None


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, check=False
    )
    if result.returncode:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git {arguments[0]} failed: {message}")
    return result.stdout.decode("utf-8", errors="surrogateescape")


def _changes(root: Path) -> list[str]:
    """Return the tracked and untracked paths that differ from HEAD."""
    entries = _git(
        root, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"
    )
    return sorted(
        entry[3:]
        for entry in entries.split("\0")
        if entry and not entry[3:].startswith(f"{BINARIES}/")
    )


def _relative(path: str, root: Path) -> Optional[str]:
    """Return path relative to root, or None when it lies outside."""
    try:
        return (root / path).resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def excluded_patterns(root: Path) -> list[str]:
    """Return the repository's own ``[tool.lint-tool] fix-exclude`` patterns."""
    path = root / "pyproject.toml"
    if not path.is_file():
        return []
    document = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap()
    patterns = document.get("tool", {}).get("lint-tool", {}).get("fix-exclude", [])
    if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
        raise ValueError(f"{path}: tool.lint-tool.fix-exclude must be a string array")
    return patterns


def is_protected(path: str, patterns: Sequence[str] = ()) -> bool:
    """Return whether the fixer must leave a repository-relative path alone."""
    pure = PurePosixPath(path)
    return (
        pure.suffix.lower() in PROTECTED_SUFFIXES
        or any(part.lower() in PROTECTED_DIRECTORIES for part in pure.parts[:-1])
        or any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)
    )


class _Layout(ast.NodeTransformer):
    """Reduce a module to what a formatter must not change."""

    def visit_Import(self, node: ast.Import) -> None:
        """Drop imports, which formatters sort and merge."""

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Drop imports, which formatters sort and merge."""

    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        """Collapse whitespace, which formatters change in docstrings."""
        if isinstance(node.value, str):
            return ast.Constant(value=" ".join(node.value.split()))
        return node


def same_python(original: str, replacement: str) -> bool:
    """Return whether two sources differ only in layout, comments and imports."""
    try:
        before, after = (
            ast.dump(_Layout().visit(ast.parse(source)))
            for source in (original, replacement)
        )
    except SyntaxError:
        return False
    return before == after


def protected_sources(root: Path, patterns: Sequence[str]) -> list[str]:
    """Return patterns for the files that protected files are exact copies of.

    Formatting a template without its golden copy would make them disagree.
    """
    paths: dict[str, list[str]] = {}
    for entry in _git(root, "ls-files", "--stage", "-z").split("\0"):
        metadata, separator, path = entry.partition("\t")
        if separator:
            paths.setdefault(metadata.split()[1], []).append(path)
    return [
        glob.escape(path)
        for copies in paths.values()
        if any(is_protected(path, patterns) for path in copies)
        for path in copies
        if not is_protected(path, patterns)
    ]


def lint(root: Path, *options: str) -> list[dict[str, Any]]:
    """Run lintrunner on every tracked file and return its findings."""
    environment = policy.lintrunner_environment(root)
    # mypy's incremental cache reports false errors after files change.
    environment["MYPY_CACHE_DIR"] = os.devnull
    result = subprocess.run(
        [*policy.lintrunner_command(), "--all-files", "--output=json", *options],
        cwd=root,
        env=environment,
        capture_output=True,
        check=False,
    )
    findings = []
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(message, dict) and "code" in message:
            findings.append(message)
    if result.returncode and not findings:
        # A crash must never look like a clean repository.
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"lintrunner failed ({result.returncode}): {detail[-2000:]}")
    return findings


def apply_patches(
    root: Path, findings: Sequence[dict[str, Any]], patterns: Sequence[str] = ()
) -> list[str]:
    """Write the formatters' replacements and return the paths changed.

    A patch replaces a whole file, so one whose original no longer matches (a
    previous patch changed the file) is left for the next pass.
    """
    changed = []
    for finding in findings:
        original, replacement = finding.get("original"), finding.get("replacement")
        if (
            finding["code"] not in FORMATTERS
            or original is None
            or replacement is None
            or original == replacement
        ):
            continue
        relative = _relative(finding.get("path") or "", root)
        if relative is None or is_protected(relative, patterns):
            continue
        # Two trailing spaces are a line break in Markdown.
        if finding["code"] == "SPACES" and relative.lower().endswith(".md"):
            continue
        if finding["code"] == "PYFMT" and not same_python(original, replacement):
            continue
        path = root / relative
        if path.is_file() and path.read_bytes() == original.encode("utf-8"):
            path.write_bytes(replacement.encode("utf-8"))
            changed.append(relative)
    return changed


def annotate_returns(root: Path, paths: Sequence[str]) -> None:
    """Add the return types Ruff can infer, such as ``-> None``."""
    if not paths:
        return
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--quiet",
            "--no-cache",
            "--select=ANN201,ANN202,ANN204,ANN205,ANN206",
            # Annotations run at import time: emit Optional[X], not X | None.
            "--target-version=py39",
            "--fix",
            "--unsafe-fixes",
            "--",
            *paths,
        ],
        cwd=root,
        capture_output=True,
        check=False,
    )
    # Ruff exits with 1 when functions it cannot infer remain.
    if result.returncode not in (0, 1):
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"ruff failed ({result.returncode}): {detail}")


def add_classifiers(path: Path) -> None:
    """Add the ``classifiers`` array the PYPROJECT linter requires."""
    document = tomlkit.parse(path.read_bytes().decode("utf-8"))
    project = document.get("project")
    if project is None or "classifiers" in project:
        return
    project["classifiers"] = ["Programming Language :: Python :: 3"]
    path.write_bytes(tomlkit.dumps(document).encode("utf-8"))


def indent_gitmodules(path: Path) -> None:
    """Indent ``.gitmodules`` with tabs, as Git itself writes it."""
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(
        b"".join(
            b"\t" + line.lstrip(b" \t") if line.startswith(b" ") else line
            for line in lines
        )
    )


def _repair(
    root: Path, findings: Sequence[dict[str, Any]], patterns: Sequence[str]
) -> None:
    """Fix reported findings for which no linter proposes a patch."""
    reported: dict[str, set[str]] = {}
    for finding in findings:
        relative = _relative(finding.get("path") or "", root)
        if relative and not is_protected(relative, patterns):
            key = finding["code"]
            if key == "MYPYSTRICT":
                key = finding["name"]
            reported.setdefault(key, set()).add(relative)
    annotate_returns(root, sorted(reported.get("[no-untyped-def]", ())))
    for relative in sorted(reported.get("PYPROJECT", ())):
        add_classifiers(root / relative)
    if ".gitmodules" in reported.get("EDITORCONFIG", ()):
        indent_gitmodules(root / ".gitmodules")


def fix(root: Path, *, skip: Sequence[str] = (), allow_dirty: bool = False) -> Report:
    """Fix one repository in place and report what remains."""
    root = root.resolve()
    if not (root / ".lintrunner.toml").is_file():
        raise ValueError("No .lintrunner.toml; run `lint-tool policy sync` first")
    if Path(_git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root:
        raise ValueError("Not the root of a Git repository")
    if not allow_dirty and _changes(root):
        raise ValueError(
            "Uncommitted changes; commit or stash them, or pass --allow-dirty"
        )
    patterns = excluded_patterns(root)
    patterns += protected_sources(root, patterns)
    policy.sync(root)
    options = [f"--skip={','.join(skip)}"] if skip else []
    before = lint(root, *options)
    _repair(root, before, patterns)
    formatters = [code for code in FORMATTERS if code not in skip]
    for _ in range(MAX_PASSES if formatters else 0):
        findings = lint(root, f"--take={','.join(formatters)}")
        if not apply_patches(root, findings, patterns):
            break
    after = lint(root, *options)
    return Report(
        path=str(root),
        changed=_changes(root),
        before=dict(Counter(finding["code"] for finding in before)),
        after=dict(Counter(finding["code"] for finding in after)),
        failed_tools=sorted(
            {finding["code"] for finding in after if finding["name"] == COMMAND_FAILED}
        ),
        remaining=[
            {
                "path": _relative(finding["path"], root) if finding["path"] else None,
                **{key: finding[key] for key in ("line", "code", "name")},
                "description": (finding.get("description") or "").strip(),
            }
            for finding in after
        ],
    )


def preview(root: Path, *, skip: Sequence[str] = ()) -> Report:
    """Fix a temporary copy and report the diff, leaving root untouched."""
    root = root.resolve()
    with tempfile.TemporaryDirectory() as temporary:
        copy = Path(temporary).resolve() / root.name
        copy.mkdir()
        listing = _git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
        )
        for name in filter(None, listing.split("\0")):
            if name.startswith(f"{BINARIES}/"):
                continue
            source, target = root / name, copy / name
            if source.is_symlink() or source.is_file():  # Not a submodule.
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target, follow_symlinks=False)
        identity = ("-c", "user.name=lint-tool", "-c", "user.email=lint-tool@localhost")
        _git(copy, "init", "--quiet")
        _git(copy, "add", "--all", "--force")
        _git(
            copy,
            *identity,
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--quiet",
            "--no-verify",
            "--message=preview",
        )
        if (root / BINARIES).is_dir():
            shutil.copytree(root / BINARIES, copy / BINARIES)
        report = fix(copy, skip=skip)
        shutil.rmtree(copy / BINARIES, ignore_errors=True)
        _git(copy, "add", "--all")
        report.diff = _git(copy, "diff", "--cached")
        report.path = str(root)
        return report


def _print_report(report: Report, *, dry_run: bool, verbose: bool) -> None:
    if report.error:
        print(f"{report.path}: ERROR: {report.error}")
        return
    if report.diff:
        print(report.diff.encode("utf-8", errors="replace").decode("utf-8"), end="")
    total = sum(report.before.values()), sum(report.after.values())
    verb = "would change" if dry_run else "changed"
    print(
        f"{report.path}: {total[0]} -> {total[1]} findings, "
        f"{verb} {len(report.changed)} files"
    )
    if report.failed_tools:
        print(f"  could not run: {', '.join(report.failed_tools)}")
    counts = Counter(report.after).most_common()
    if counts:
        # Counts can rise: mypy checks a function's body once it is annotated.
        print(
            "  remaining: "
            + ", ".join(
                f"{code} {count}" + (f" (+{growth})" if growth > 0 else "")
                for code, count in counts
                for growth in (count - report.before.get(code, 0),)
            )
        )
    if verbose:
        for item in report.remaining:
            location = f"{item['path'] or '<repository>'}:{item['line'] or 1}"
            summary = item["description"].partition("\n")[0]
            print(f"  {location}: {item['code']} {item['name']}: {summary}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Fix one or more repositories; return 1 while findings remain."""
    parser = argparse.ArgumentParser(
        prog="lint-tool fix", description=__doc__, allow_abbrev=False
    )
    parser.add_argument("roots", nargs="*", type=Path, default=[Path.cwd()])
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the diff without changing the repositories",
    )
    parser.add_argument(
        "--skip",
        default="",
        metavar="CODES",
        help="Comma-separated linters not to run, e.g. CLANGTIDY",
    )
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Also fix repositories that have uncommitted changes",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="List every remaining finding"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable reports"
    )
    args = parser.parse_args(argv)
    skip = [code.strip() for code in args.skip.split(",") if code.strip()]
    reports = []
    for root in args.roots:
        try:
            if args.dry_run:
                report = preview(root, skip=skip)
            else:
                report = fix(root, skip=skip, allow_dirty=args.allow_dirty)
        except (OSError, ValueError, TOMLParseError) as error:
            # One broken repository must not hide the others' results.
            report = Report(path=str(root), error=str(error))
        reports.append(report)
        if not args.json:
            _print_report(report, dry_run=args.dry_run, verbose=args.verbose)
    if args.json:
        print(json.dumps([asdict(report) for report in reports]))
    elif skip:
        print(f"Not checked (--skip): {', '.join(skip)}")
    return int(any(report.error or report.after for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
