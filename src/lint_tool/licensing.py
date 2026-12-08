# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Apply and verify the shared noncommercial/commercial dual licence.

The terms live in ``profiles/license/``. A repository records its own exceptions
in an optional ``.license.toml``::

    hold = "reason"                  # change nothing in this repository
    exclude = ["include/vtk/**"]     # third-party files to leave alone
    appendix = ["LICENSES/VTK.txt"]  # third-party terms appended to LICENSE

    [mixed]                          # our changes on top of permissive code
    "include/half.h" = "BSD-3-Clause AND MIT"

Files carrying another party's notice are reported and left unchanged.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import asdict, dataclass
from fnmatch import fnmatchcase
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Any, Optional, Sequence

import tomlkit

from lint_tool.policy import _safe_path, profile_manifest
from tomlkit.exceptions import ParseError as TOMLParseError

PROFILE = files("lint_tool").joinpath("profiles/license")
REPOSITORY_CONFIG = ".license.toml"

SLASH_SUFFIXES = frozenset(
    ".h .hh .hpp .hxx .inl .ipp .tpp .txx .c .cc .cpp .cxx .cu .cuh .hip .m .mm "
    ".metal .proto .java".split()
)
HASH_SUFFIXES = frozenset(".py .pyi .sh .cmake .bzl .bazel".split())
HASH_NAMES = frozenset({"CMakeLists.txt", "BUILD", "WORKSPACE"})
# Directory names whose content is vendored, generated, or compared byte for byte.
SKIPPED_DIRECTORIES = frozenset(
    "ThirdParty third_party vendor fixtures golden .git .lintbin node_modules".split()
)

# Build trees such as build/, build-asan/ or bazel-bin/, but not builders/.
BUILD_DIRECTORY = re.compile(r"build([-_.].*)?|cmake-build-.*|bazel-.*")
HEAD_LINES = 45
SPDX_TAG = "SPDX-License-" + "Identifier:"
SPDX_LINE = re.compile(SPDX_TAG + r"[ \t]*(?P<expression>[^\r\n]*)")
SPDX_SUFFIX = re.compile(r"[ \t]*(\*/|-->|--)[ \t]*$")
# A notice names a year, or "(c)" and a holder (VTK's gives no year).
COPYRIGHT_LINE = re.compile(
    r"(?:[Cc]opyright|COPYRIGHT)[ \t]*(?:\([Cc]\)|©)?[ \t]*(?:19|20)\d\d"
    r"|(?:(?:[Cc]opyright|COPYRIGHT)[ \t]*(?:\([Cc]\)|©)|©)[ \t]+[A-Z][a-z]"
)
ORIGIN = re.compile(
    r"\b(?:[Aa]dapted|[Pp]orted|[Cc]opied|[Dd]erived|[Bb]ased)[ \t]+(?:from|on)[ \t]+"
    r"(?:the[ \t]+)?(?P<origin>[A-Za-z][\w+.-]*?)(?=['’]s|[^\w+.-]|\.?$)"
)
FOREIGN_TERMS = (
    "Mozilla Public",
    "Redistribution and use in source and binary",
    "Apache License",
    "Permission is hereby granted",
    "Boost Software License",
)
# The title line of our former banners, e.g. "XSigma: High-Performance ... Library".
BANNER_TITLE = re.compile(r"\w+: High-Performance [\w ]*Library")
README_BEGIN = "<!-- license:begin (managed by lint-tool license) -->"
README_END = "<!-- license:end -->"
# Words showing that an existing README section records somebody else's terms.
# BSD and MIT text itself says "derived from this software" and "copyright notice".
ATTRIBUTION_WORDS = re.compile(
    r"third[- ]party|derived(?! from this software)|adapted|vendored|provenance|"
    r"(?-i:NOTICE\b(?! AND))|VTK|PyTorch|Eigen",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Finding:
    """One difference from the licence policy.

    ``blocking`` findings make ``check`` fail. The others record material the
    tool deliberately left alone, for a person to review.
    """

    path: str
    description: str
    blocking: bool = True


@dataclass(frozen=True)
class Terms:
    """The shared licence settings."""

    values: dict[str, Any]

    @property
    def expression(self) -> str:
        return f"{self.values['free_id']} OR {self.values['commercial_id']}"

    def is_ours(self, expression: str) -> bool:
        return expression in self.values["replaces"] or self.expression in expression

    def names_us(self, text: str) -> bool:
        lowered = text.lower()
        return any(name.lower() in lowered for name in self.values["holder_aliases"])


def load_terms() -> Terms:
    """Read the packaged licence settings."""
    text = PROFILE.joinpath("license.toml").read_text(encoding="utf-8")
    return Terms(tomlkit.parse(text).unwrap())


def _render(name: str, terms: Terms, **extra: str) -> str:
    template = Template(PROFILE.joinpath(name).read_text(encoding="utf-8"))
    return template.substitute(
        {**terms.values, "expression": terms.expression, **extra}
    )


def _read_text(path: Path) -> Optional[tuple[str, str]]:
    """Return (text with LF endings, original newline), or None if not UTF-8."""
    try:
        raw = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None
    newline = "\r\n" if "\r\n" in raw else "\n"
    return raw.replace("\r\n", "\n"), newline


def _comment_prefix(path: Path) -> Optional[str]:
    name = path.name[:-3] if path.name.endswith(".in") else path.name
    if name in HASH_NAMES:
        return "#"
    suffix = Path(name).suffix
    if suffix in SLASH_SUFFIXES:
        return "//"
    return "#" if suffix in HASH_SUFFIXES else None


def _repository_files(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"{root}: not a git repository")
    return sorted(set(filter(None, result.stdout.decode("utf-8").split("\0"))))


def _skipped(relative: str, managed: frozenset[str]) -> bool:
    directories = relative.split("/")[:-1]
    return relative in managed or any(
        part in SKIPPED_DIRECTORIES or BUILD_DIRECTORY.fullmatch(part)
        for part in directories
    )


def _expressions(head: str) -> list[str]:
    return [
        SPDX_SUFFIX.sub("", match.group("expression")).strip()
        for match in SPDX_LINE.finditer(head)
    ]


def _leading_comment(lines: Sequence[str], prefix: str) -> str:
    """Return the comment block at the top of a file, where provenance is noted."""
    comment = []
    in_block = False
    for line in lines[:HEAD_LINES]:
        stripped = line.strip()
        if in_block:
            in_block = "*/" not in stripped
        elif prefix == "//" and stripped.startswith("/*"):
            in_block = "*/" not in stripped
        elif stripped and not stripped.startswith(
            (prefix, '"""') if prefix == "#" else (prefix, "#pragma once")
        ):
            break
        comment.append(line)
    return "\n".join(comment)


def _third_party(text: str, prefix: str, terms: Terms) -> tuple[list[str], str]:
    """Return (reasons to leave a file alone, licences of known upstreams)."""
    reasons = []
    upstream: list[str] = []
    for line in text.splitlines():
        if COPYRIGHT_LINE.search(line) and not terms.names_us(line):
            reasons.append("another party's copyright notice")
            break
    comment = _leading_comment(text.splitlines(), prefix)
    known = terms.values["known_origins"]
    own = {name.lower() for name in terms.values["first_party_origins"]}
    for match in ORIGIN.finditer(comment):
        origin = match.group("origin")
        if origin in known:
            upstream.append(known[origin])
        elif origin.lower() not in own and origin[0].isupper():
            reasons.append(f"says it is adapted from {origin}")
    reasons.extend(f"mentions '{term}'" for term in FOREIGN_TERMS if term in comment)
    head = "\n".join(text.splitlines()[:HEAD_LINES])
    declared = _expressions(head)
    # Beside our own expression, another one is the upstream line we wrote.
    for expression in [] if terms.expression in declared else declared:
        # A quoted identifier in code is data, not a declaration.
        if expression[:1] not in {"", '"', "'"} and not terms.is_ours(expression):
            reasons.append(f"declares {expression}")
    return reasons, " AND ".join(dict.fromkeys(upstream))


def _strip_banner(text: str, terms: Terms) -> str:
    """Remove our former licence block, keeping descriptions and attributions."""
    head_end = len("".join(text.splitlines(keepends=True)[:HEAD_LINES]))
    match = next(
        (
            item
            for item in re.finditer(r"/\*.*?\*/[ \t]*\n?", text, re.DOTALL)
            if item.start() < head_end
            and "\n" in item.group(0).strip()
            and any(terms.is_ours(name) for name in _expressions(item.group(0)))
        ),
        None,
    )
    if match is None:
        return text

    block = match.group(0).strip()
    body = block[2:-2].split("\n")
    # The long form explains the old terms, ending with the website.
    start = next(
        (i for i, line in enumerate(body) if "This file is part of" in line), None
    )
    end = next((i for i, line in enumerate(body) if "Website:" in line), None)
    if "dual-license model" in block:
        if start is None or end is None or end < start:
            return text
        del body[start : end + 1]

    kept: list[str] = []
    for line in body:
        content = line.strip().lstrip("*").strip()
        if BANNER_TITLE.fullmatch(content) or (
            content.startswith(SPDX_TAG) and terms.is_ours(_expressions(content)[0])
        ):
            continue
        # Never leave two empty lines in a row, or one at the start.
        if not content and (not kept or not kept[-1].strip(" *")):
            continue
        kept.append(line.rstrip() or " *")
    while kept and not kept[-1].strip(" *"):
        kept.pop()

    before = text[: match.start()]
    after = text[match.end() :].lstrip("\n")
    if kept:
        after = "/*\n" + "\n".join(kept) + "\n */\n\n" + after
    elif before.strip() and not before.endswith("\n\n"):
        # Keep apart the lines that the block used to separate.
        before += "\n"
    return before + after


def _is_our_line(line: str, prefix: str, terms: Terms) -> bool:
    stripped = line.strip()
    if prefix == "//" and stripped.startswith("/*") and stripped.endswith("*/"):
        stripped = stripped[2:-2].strip()
    elif stripped.startswith(prefix):
        stripped = stripped[len(prefix) :].strip()
    else:
        return False
    if stripped.startswith("SPDX-FileCopyrightText:"):
        return terms.names_us(stripped)
    return stripped.startswith(SPDX_TAG) and terms.is_ours(_expressions(stripped)[0])


def apply_header(text: str, prefix: str, upstream: str, terms: Terms) -> str:
    """Return ``text`` with exactly one current licence header.

    An upstream licence gets its own line; REUSE combines the lines with AND.
    """
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    text = text[len(bom) :]
    preamble = ""
    match = re.match(r"(#![^\n]*\n)?([ \t]*#[^\n]*coding[:=][^\n]*\n)?", text)
    if match:
        preamble, text = match.group(0), text[match.end() :]
    if prefix == "//":
        text = _strip_banner(text, terms)

    lines = text.split("\n")
    kept: list[str] = []
    removed_at: Optional[int] = None
    upstream_line = f"{prefix} {SPDX_TAG} {upstream}"
    for index, line in enumerate(lines):
        if index < HEAD_LINES and (
            _is_our_line(line, prefix, terms)
            # The upstream line directly under a header written earlier.
            or (upstream and removed_at == len(kept) and line == upstream_line)
        ):
            removed_at = len(kept)
            continue
        kept.append(line)
    while kept and not kept[0].strip():
        kept.pop(0)

    values = terms.values
    header = [
        f"{prefix} SPDX-FileCopyrightText: Copyright (c) "
        f"{values['years']} {values['holder']}",
        f"{prefix} {SPDX_TAG} {terms.expression}",
    ]
    if upstream:
        header.append(f"{prefix} {SPDX_TAG} {upstream}")
    body = "\n".join(kept)
    separator = "\n" if body else ""
    return bom + preamble + "\n".join(header) + "\n" + separator + body


def _lookup(relative: str, table: dict[str, str]) -> Optional[str]:
    return next(
        (value for pattern, value in table.items() if fnmatchcase(relative, pattern)),
        None,
    )


def _plan_source(
    path: Path,
    relative: str,
    config: dict[str, Any],
    terms: Terms,
) -> tuple[Optional[str], list[Finding]]:
    if any(fnmatchcase(relative, item) for item in config.get("exclude", [])):
        return None, []
    prefix = _comment_prefix(path)
    loaded = _read_text(path)
    if loaded is None:
        return None, []
    text, newline = loaded
    head = "\n".join(text.split("\n")[:HEAD_LINES])
    if prefix is None:
        # Documents and data get no new header; only our old identifier moves on.
        old = [item for item in _expressions(head) if item in terms.values["replaces"]]
        if not old or path.suffix not in {".xml", ".xsd", ".sql", ".j2"}:
            return None, []
        updated = text
        for item in dict.fromkeys(old):
            updated = updated.replace(
                f"{SPDX_TAG} {item}", f"{SPDX_TAG} {terms.expression}", 1
            )
    else:
        if not text.strip():
            return None, []
        reasons, upstream = _third_party(text, prefix, terms)
        configured = _lookup(relative, config.get("mixed", {}))
        if configured is not None:
            upstream = configured
        elif reasons:
            return None, [
                Finding(relative, f"Left unchanged: {reasons[0]}", blocking=False)
            ]
        wanted = [terms.expression, *([upstream] if upstream else [])]
        declared = _expressions(head)
        if all(item in declared for item in wanted):
            return None, []
        updated = apply_header(text, prefix, upstream, terms)
        leftover = _expressions("\n".join(updated.split("\n")[:HEAD_LINES]))
        if any(item in terms.values["replaces"] for item in leftover):
            return None, [
                Finding(relative, "Unrecognised header layout; edit it by hand")
            ]
    return updated.replace("\n", newline), [
        Finding(relative, "Licence header is missing or out of date")
    ]


def _plan_license(
    root: Path, config: dict[str, Any], terms: Terms
) -> tuple[dict[str, str], list[Finding]]:
    free_id = terms.values["free_id"]
    free_text = PROFILE.joinpath(f"{free_id}.txt").read_text(encoding="utf-8")
    license_text = _render(
        "LICENSE.template", terms, repository=root.name, free_text=free_text.rstrip()
    )
    license_text = license_text.rstrip() + "\n"
    for name in config.get("appendix", []):
        appendix = _safe_path(root, name).read_text(encoding="utf-8")
        license_text += (
            "\n" + "-" * 78 + "\n\nTHIRD-PARTY TERMS\n\n" + appendix.rstrip() + "\n"
        )

    target = _safe_path(root, "LICENSE")
    if target.is_file():
        current = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        kept = {line.strip() for line in license_text.split("\n")}
        for line in current.split("\n"):
            if (
                COPYRIGHT_LINE.search(line)
                and not terms.names_us(line)
                and line.strip() not in kept
            ):
                return {}, [
                    Finding(
                        "LICENSE",
                        "Holds third-party terms; move them to a file listed in "
                        f"'appendix' in {REPOSITORY_CONFIG}",
                    )
                ]
    return {
        "LICENSE": license_text,
        f"LICENSES/{free_id}.txt": free_text,
        f"LICENSES/{terms.values['commercial_id']}.txt": _render(
            "Commercial.template", terms
        ),
    }, []


def _readme_block(terms: Terms) -> str:
    values = terms.values
    return (
        f"{README_BEGIN}\n"
        "Dual licensed:\n\n"
        "- **Free for noncommercial use**, including research, study and academic "
        f"work, under [{values['free_id']}](LICENSE).\n"
        "- **Commercial use requires a commercial licence** from "
        f"{values['holder']}: <{values['contact']}>.\n\n"
        "Third-party material keeps its own licence.\n"
        f"{README_END}"
    )


def update_readme(text: str, terms: Terms) -> tuple[str, bool]:
    """Return the updated README and whether old licence text needs review."""
    block = _readme_block(terms)
    badge = (
        "![License: noncommercial or commercial](https://img.shields.io/badge/"
        "license-noncommercial%20%2F%20commercial-blue.svg)"
    )
    text = re.sub(
        r"!\[[^\]\n]*\]\(https://img\.shields\.io/badge/license-[^)\n]*\)",
        badge,
        text,
    )
    if README_BEGIN in text and README_END in text:
        pattern = re.escape(README_BEGIN) + r".*?" + re.escape(README_END)
        return re.sub(pattern, lambda _: block, text, flags=re.DOTALL), False

    # Headings inside fenced code blocks are not headings.
    headings = []
    fenced = False
    offset = 0
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            match = re.match(r"(#{1,6})[ \t]+(.*)", line)
            if match:
                headings.append(
                    (offset, offset + len(line), len(match[1]), match[2].strip())
                )
        offset += len(line)

    for index, (_, body_start, level, title) in enumerate(headings):
        if level == 1 or not re.search(r"\blicen[cs]", title, re.IGNORECASE):
            continue
        end = next(
            (item[0] for item in headings[index + 1 :] if item[2] <= level),
            len(text),
        )
        body = text[body_start:end].strip("\n")
        review = bool(ATTRIBUTION_WORDS.search(body))
        replacement = f"\n{block}\n"
        if review:
            replacement += f"\n{body}\n"
        if end < len(text):
            replacement += "\n"
        return text[:body_start].rstrip("\n") + "\n" + replacement + text[end:], review
    return text.rstrip("\n") + f"\n\n## License\n\n{block}\n", False


def _plan_metadata(root: Path, terms: Terms) -> tuple[dict[str, str], list[Finding]]:
    updates: dict[str, str] = {}
    findings = []
    readme = _safe_path(root, "README.md")
    if readme.is_file():
        loaded = _read_text(readme)
        if loaded:
            text, newline = loaded
            updated, review = update_readme(text, terms)
            updates["README.md"] = updated.replace("\n", newline)
            if review:
                findings.append(
                    Finding(
                        "README.md",
                        "Review the older text kept under the licence block",
                        blocking=False,
                    )
                )
    project = _safe_path(root, "pyproject.toml")
    if project.is_file():
        loaded = _read_text(project)
        if loaded:
            text, newline = loaded
            document = tomlkit.parse(text)
            table = document.get("project")
            if table is not None:
                if table.get("license") != terms.expression:
                    table["license"] = terms.expression
                classifiers = table.get("classifiers", [])
                for index in reversed(range(len(classifiers))):
                    if str(classifiers[index]).startswith("License ::"):
                        del classifiers[index]
                updates["pyproject.toml"] = tomlkit.dumps(document).replace(
                    "\n", newline
                )
    return updates, findings


def plan(root: Path) -> tuple[dict[str, str], list[Finding]]:
    """Return the files that sync would write, and everything worth reporting."""
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"Repository directory does not exist: {root}")
    terms = load_terms()
    config: dict[str, Any] = {}
    config_path = _safe_path(root, REPOSITORY_CONFIG)
    if config_path.is_file():
        config = tomlkit.parse(config_path.read_text(encoding="utf-8")).unwrap()
    unknown = set(config) - {"hold", "exclude", "appendix", "mixed"}
    if unknown:
        raise ValueError(f"{config_path}: unknown keys {sorted(unknown)}")
    if config.get("hold"):
        note = f"On hold: {config['hold']}"
        return {}, [Finding(REPOSITORY_CONFIG, note, blocking=False)]

    updates, findings = _plan_license(root, config, terms)
    metadata, notes = _plan_metadata(root, terms)
    updates.update(metadata)
    findings.extend(notes)

    changed: dict[str, str] = {}
    for relative, content in updates.items():
        path = _safe_path(root, relative)
        current = path.read_bytes() if path.is_file() else None
        if current is None or current.replace(b"\r\n", b"\n") != content.replace(
            "\r\n", "\n"
        ).encode("utf-8"):
            changed[relative] = content
            findings.append(Finding(relative, "Differs from the licence policy"))

    # Files owned by the lint policy must stay identical to it.
    managed = frozenset(profile_manifest()["files"])
    for relative in _repository_files(root):
        path = root / relative
        if _skipped(relative, managed) or path.is_symlink() or not path.is_file():
            continue
        source, source_findings = _plan_source(path, relative, config, terms)
        findings.extend(source_findings)
        if source is not None:
            changed[relative] = source
    return changed, findings


def check(root: Path) -> list[Finding]:
    """Report every difference from the licence policy."""
    return plan(root)[1]


def sync(root: Path, *, dry_run: bool = False) -> list[Finding]:
    """Apply the licence. Repeated runs change nothing."""
    changed, findings = plan(root)
    if not dry_run:
        root = root.resolve()
        targets = [(_safe_path(root, name), text) for name, text in changed.items()]
        for path, text in targets:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
    return findings


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Check or apply the dual licence in one or more repositories."""
    parser = argparse.ArgumentParser(description=main.__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("check", "sync"))
    parser.add_argument("roots", nargs="*", type=Path, default=[Path.cwd()])
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview sync without writing"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable findings"
    )
    args = parser.parse_args(argv)
    if args.dry_run and args.action != "sync":
        parser.error("--dry-run is only valid with sync")

    results: list[dict[str, Any]] = []
    failed = False
    for root in args.roots or [Path.cwd()]:
        applied = args.action == "sync" and not args.dry_run
        try:
            if applied:
                sync(root)
                findings = check(root)
            else:
                findings = check(root)
        except (OSError, ValueError, TOMLParseError) as error:
            findings = [Finding(str(root), str(error))]
        blocking = any(finding.blocking for finding in findings)
        failed = failed or blocking
        results.extend(
            {"repository": str(root), **asdict(finding)} for finding in findings
        )
        if not args.json:
            for finding in findings:
                label = "error" if finding.blocking else "note"
                print(f"{root}/{finding.path}: {label}: {finding.description}")
            if not blocking:
                print(f"{root}: licence {'synchronized' if applied else 'OK'}")
    if args.json:
        print(json.dumps(results))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
