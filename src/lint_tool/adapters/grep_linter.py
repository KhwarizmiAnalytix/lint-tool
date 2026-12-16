"""
Generic linter that greps for a pattern and optionally suggests replacements.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import time
import tokenize
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from lint_tool.reference_data import table_error

IS_WINDOWS: bool = os.name == "nt"


class LintSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    ADVICE = "advice"
    DISABLED = "disabled"


class LintMessage(NamedTuple):
    path: str | None
    line: int | None
    char: int | None
    code: str
    severity: LintSeverity
    name: str
    original: str | None
    replacement: str | None
    description: str | None


def as_posix(name: str) -> str:
    return name.replace("\\", "/") if IS_WINDOWS else name


def parse_match(matching_line: str) -> tuple[str, int | None]:
    """Parse grep's filename and optional line, including Windows drive paths."""
    match = re.match(r"^(.*?):(\d+):", matching_line)
    if match is None:
        return matching_line, None
    return match[1], int(match[2])


def matching_comment_lines(filename: str, pattern: str) -> set[int]:
    """Find Python comment directives without treating strings as comments."""
    with tokenize.open(filename) as source:
        return {
            item.start[0]
            for item in tokenize.generate_tokens(source.readline)
            if item.type == tokenize.COMMENT and re.search(pattern, item.string)
        }


def run_command(
    args: list[str],
) -> subprocess.CompletedProcess[bytes]:
    logging.debug("$ %s", " ".join(args))
    start_time = time.monotonic()
    try:
        return subprocess.run(
            args,
            capture_output=True,
        )
    finally:
        end_time = time.monotonic()
        logging.debug("took %dms", (end_time - start_time) * 1000)


def lint_file(
    matching_line: str,
    allowlist_pattern: str,
    replace_pattern: str,
    linter_name: str,
    error_name: str,
    error_description: str,
) -> LintMessage | None:
    """Report one matching line and optionally prepare a whole-file patch.

    Return no finding when the file matches the allowlist. Command failures
    produce diagnostics without proposing replacement text.
    """
    # matching_line looks like:
    #   tools/linter/clangtidy_linter.py:13:import foo.bar.baz
    filename, line_number = parse_match(matching_line)

    if allowlist_pattern:
        try:
            proc = run_command(["grep", "-nEHI", allowlist_pattern, filename])
            if proc.returncode not in (0, 1):
                raise subprocess.CalledProcessError(
                    proc.returncode, proc.args, proc.stdout, proc.stderr
                )
        except (OSError, subprocess.CalledProcessError) as err:
            return LintMessage(
                path=None,
                line=None,
                char=None,
                code=linter_name,
                severity=LintSeverity.ERROR,
                name="command-failed",
                original=None,
                replacement=None,
                description=(
                    f"Failed due to {err.__class__.__name__}:\n{err}"
                    if not isinstance(err, subprocess.CalledProcessError)
                    else (
                        "COMMAND (exit code {returncode})\n"
                        "{command}\n\n"
                        "STDERR\n{stderr}\n\n"
                        "STDOUT\n{stdout}"
                    ).format(
                        returncode=err.returncode,
                        command=" ".join(as_posix(x) for x in err.cmd),
                        stderr=err.stderr.decode("utf-8").strip() or "(empty)",
                        stdout=err.stdout.decode("utf-8").strip() or "(empty)",
                    )
                ),
            )

        # allowlist pattern was found, abort lint
        if proc.returncode == 0:
            return None

    original = None
    replacement = None
    if replace_pattern:
        try:
            with open(filename, encoding="utf-8") as source:
                original = source.read()
            proc = run_command(["sed", "-r", replace_pattern, filename])
            proc.check_returncode()
            replacement = proc.stdout.decode("utf-8")
        except (OSError, UnicodeError, subprocess.CalledProcessError) as err:
            return LintMessage(
                path=None,
                line=None,
                char=None,
                code=linter_name,
                severity=LintSeverity.ERROR,
                name="command-failed",
                original=None,
                replacement=None,
                description=(
                    f"Failed due to {err.__class__.__name__}:\n{err}"
                    if not isinstance(err, subprocess.CalledProcessError)
                    else (
                        "COMMAND (exit code {returncode})\n"
                        "{command}\n\n"
                        "STDERR\n{stderr}\n\n"
                        "STDOUT\n{stdout}"
                    ).format(
                        returncode=err.returncode,
                        command=" ".join(as_posix(x) for x in err.cmd),
                        stderr=err.stderr.decode("utf-8").strip() or "(empty)",
                        stdout=err.stdout.decode("utf-8").strip() or "(empty)",
                    )
                ),
            )

    return LintMessage(
        path=filename,
        line=line_number,
        char=None,
        code=linter_name,
        severity=LintSeverity.ERROR,
        name=error_name,
        original=original,
        replacement=replacement,
        description=error_description,
    )


def main() -> None:
    """Search the files with grep and print one JSON lint message per finding.

    Command failures are reported as lint messages and the process exits 0, as
    lintrunner expects. A file matching the allowlist pattern is skipped.
    """
    parser = argparse.ArgumentParser(
        description="grep wrapper linter.",
        fromfile_prefix_chars="@",
    )
    parser.add_argument(
        "--pattern",
        required=True,
        help="pattern to grep for",
    )
    parser.add_argument(
        "--allowlist-pattern",
        help="if this pattern is true in the file, we don't grep for pattern",
    )
    parser.add_argument(
        "--linter-name",
        required=True,
        help="name of the linter",
    )
    parser.add_argument(
        "--comments-only",
        action="store_true",
        help="for Python files, match comment tokens rather than string contents",
    )
    parser.add_argument(
        "--require-match",
        action="store_true",
        help="report files missing the pattern instead of lines containing it",
    )
    parser.add_argument(
        "--match-first-only",
        action="store_true",
        help="only match the first hit in the file",
    )
    parser.add_argument(
        "--error-name",
        required=True,
        help="human-readable description of what the error is",
    )
    parser.add_argument(
        "--error-description",
        required=True,
        help="message to display when the pattern is found",
    )
    parser.add_argument(
        "--replace-pattern",
        help=(
            "the form of a pattern passed to `sed -r`. "
            "If specified, this will become proposed replacement text."
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="verbose logging",
    )
    parser.add_argument(
        "filenames",
        nargs="+",
        help="paths to lint",
    )
    args = parser.parse_args()

    logging.basicConfig(
        format="<%(threadName)s:%(levelname)s> %(message)s",
        level=logging.NOTSET
        if args.verbose
        else logging.DEBUG
        if len(args.filenames) < 1000
        else logging.INFO,
        stream=sys.stderr,
    )

    if args.linter_name == "TABS":
        ordinary = []
        for filename in args.filenames:
            if Path(filename).suffix.lower() != ".tsv":
                ordinary.append(filename)
                continue
            error = table_error(Path(filename))
            if error:
                number, detail = error
                message = LintMessage(
                    filename,
                    number,
                    None,
                    args.linter_name,
                    LintSeverity.ERROR,
                    "invalid-tsv",
                    None,
                    None,
                    detail,
                )
                print(json.dumps(message._asdict()), flush=True)
        args.filenames = ordinary

    files_with_matches = []
    if args.require_match:
        files_with_matches = ["--files-without-match"]
    elif args.match_first_only:
        files_with_matches = ["--files-with-matches"]

    lines = []
    try:
        # Split the grep command into multiple batches to avoid hitting the
        # command line length limit of ~1M on my machine
        arg_length = sum(len(x) for x in args.filenames)
        batches = arg_length // 750000 + 1
        batch_size = max(1, len(args.filenames) // batches)
        for i in range(0, len(args.filenames), batch_size):
            proc = run_command(
                [
                    "grep",
                    "-nEHI",
                    *files_with_matches,
                    args.pattern,
                    *args.filenames[i : i + batch_size],
                ]
            )
            if proc.returncode not in (0, 1):
                raise subprocess.CalledProcessError(
                    proc.returncode, proc.args, proc.stdout, proc.stderr
                )
            lines.extend(proc.stdout.decode().splitlines())
    except (OSError, UnicodeError, subprocess.CalledProcessError) as err:
        err_msg = LintMessage(
            path=None,
            line=None,
            char=None,
            code=args.linter_name,
            severity=LintSeverity.ERROR,
            name="command-failed",
            original=None,
            replacement=None,
            description=(
                f"Failed due to {err.__class__.__name__}:\n{err}"
                if not isinstance(err, subprocess.CalledProcessError)
                else (
                    "COMMAND (exit code {returncode})\n"
                    "{command}\n\n"
                    "STDERR\n{stderr}\n\n"
                    "STDOUT\n{stdout}"
                ).format(
                    returncode=err.returncode,
                    command=" ".join(as_posix(x) for x in err.cmd),
                    stderr=err.stderr.decode("utf-8").strip() or "(empty)",
                    stdout=err.stdout.decode("utf-8").strip() or "(empty)",
                )
            ),
        )
        print(json.dumps(err_msg._asdict()), flush=True)
        sys.exit(0)

    checked_files: set[str] = set()
    ignored_files: set[str] = set()
    comment_lines: dict[str, set[int]] = {}
    for line in lines:
        filename, line_number = parse_match(line)
        if filename in ignored_files:
            continue
        if args.comments_only and filename.endswith(".py"):
            try:
                if filename not in comment_lines:
                    comment_lines[filename] = matching_comment_lines(
                        filename, args.pattern
                    )
            except (OSError, SyntaxError, tokenize.TokenError) as err:
                message = LintMessage(
                    path=filename,
                    line=None,
                    char=None,
                    code=args.linter_name,
                    severity=LintSeverity.ERROR,
                    name="command-failed",
                    original=None,
                    replacement=None,
                    description=f"Could not parse Python comments: {err}",
                )
                print(json.dumps(message._asdict()), flush=True)
                ignored_files.add(filename)
                continue
            if line_number not in comment_lines[filename]:
                continue
        first_match = filename not in checked_files
        lint_message = lint_file(
            line,
            args.allowlist_pattern if first_match else "",
            args.replace_pattern if first_match else "",
            args.linter_name,
            args.error_name,
            args.error_description,
        )
        checked_files.add(filename)
        if lint_message is None:
            ignored_files.add(filename)
        if lint_message is not None:
            print(json.dumps(lint_message._asdict()), flush=True)
            if lint_message.name == "command-failed":
                ignored_files.add(filename)


if __name__ == "__main__":
    main()
