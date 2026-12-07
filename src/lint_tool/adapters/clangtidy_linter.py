from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from enum import Enum
from functools import lru_cache
from pathlib import Path
from sysconfig import get_paths as gp
from typing import NamedTuple

from lint_tool.adapters._linter.host import (
    compile_commands_dir,
    header_filter_regex,
    host_root,
)


def find_best_build_dir(preferred: str | None) -> Path | None:
    """Pick the compile_commands.json directory for clang-tidy -p."""
    return compile_commands_dir(preferred)


# Returns '/usr/local/include/python<version number>'
def get_python_include_dir() -> str:
    return gp()["include"]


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


# xsigma/core/Key.cpp:281:26: error: 'k' used after move [bugprone-use-after-move]
RESULTS_RE: re.Pattern[str] = re.compile(
    r"""(?mx)
    ^
    (?P<file>.*?):
    (?P<line>\d+):
    (?:(?P<column>-?\d+):)?
    \s(?P<severity>\S+?):?
    \s(?P<message>.*)
    \s(?P<code>\[.*\])
    $
    """
)


def run_command(
    args: list[str],
) -> subprocess.CompletedProcess[bytes]:
    logging.debug("$ %s", " ".join(args))
    start_time = time.monotonic()
    try:
        return subprocess.run(
            args,
            capture_output=True,
            check=False,
        )
    finally:
        end_time = time.monotonic()
        logging.debug("took %dms", (end_time - start_time) * 1000)


# Severity is either "error" or "note":
# https://github.com/python/mypy/blob/8b47a032e1317fb8e3f9a818005a6b63e9bf0311/mypy/errors.py#L46-L47
severities = {
    "error": LintSeverity.ERROR,
    "warning": LintSeverity.WARNING,
}


def clang_search_dirs() -> list[str]:
    # Compilers are ordered based on fallback preference
    # We pick the first one that is available on the system
    compilers = ["clang", "gcc", "cpp", "cc"]
    compilers = [c for c in compilers if shutil.which(c) is not None]
    if len(compilers) == 0:
        raise RuntimeError(f"None of {compilers} were found")
    compiler = compilers[0]

    result = subprocess.run(
        [compiler, "-E", "-x", "c++", "-", "-v"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
    )
    stderr = result.stderr.decode().strip().split("\n")
    search_start = r"#include.*search starts here:"
    search_end = r"End of search list."

    append_path = False
    search_paths = []
    for line in stderr:
        if re.match(search_start, line):
            if append_path:
                continue
            else:
                append_path = True
        elif re.match(search_end, line):
            break
        elif append_path:
            search_paths.append(line.strip())

    return search_paths


@lru_cache(maxsize=1)
def extra_include_args() -> tuple[str, ...]:
    """Optional -I flags; skip host paths that do not exist."""
    include_dir = [get_python_include_dir(), *clang_search_dirs()]
    llvm_openmp = Path("/usr/lib/llvm-11/include/openmp")
    if llvm_openmp.is_dir():
        include_dir.insert(0, str(llvm_openmp))
    root = host_root()
    for extra in (
        root / "ThirdParty" / "pybind11" / "include",
        root / "third_party" / "pybind11" / "include",
    ):
        if extra.is_dir():
            include_dir.append(str(extra))
            break
    args: list[str] = []
    for directory in include_dir:
        args += ["--extra-arg", f"-I{directory}"]
    return tuple(args)


EXCLUDE_HEADER_FILTER = r".*/(ThirdParty|third_party|3rdparty|third-party)/.*"
HEADER_EXTENSIONS = (".h", ".hxx", ".hpp")
# --exclude-header-filter requires LLVM 19+ (Ubuntu 24.04 apt clang-tidy is 18).
_EXCLUDE_HEADER_FILTER_MIN_MAJOR = 19


@lru_cache(maxsize=None)
def clang_tidy_major_version(binary: str) -> int:
    """Return clang-tidy's major version, or 0 if it cannot be parsed."""
    try:
        out = subprocess.check_output(
            [binary, "--version"],
            text=True,
            stderr=subprocess.STDOUT,
        )
    except (OSError, subprocess.CalledProcessError):
        return 0
    match = re.search(r"version\s+(\d+)", out)
    major = int(match.group(1)) if match else 0
    return major


def load_compiled_files(build_dir: Path) -> set[str]:
    """Absolute paths of every file with a real compile_commands.json entry."""
    try:
        with open(build_dir / "compile_commands.json", encoding="utf-8") as f:
            entries = json.load(f)
    except (OSError, json.JSONDecodeError):
        return set()
    return {
        str(Path(e["file"]).resolve())
        for e in entries
        if isinstance(e.get("file"), str)
    }


def check_file(
    filename: str,
    binary: str,
    build_dir: Path,
    compiled_files: set[str],
    config: str | None = None,
) -> list[LintMessage]:
    # Headers are never their own translation unit -- compile_commands.json
    # only ever has entries for actually-compiled .cpp/.cc/.c files, so a
    # header checked directly here has no real compile command to use.
    # clang-tidy would fall back to a synthesized/guessed one missing the
    # project's real -D/-I flags, which can silently produce incomplete or
    # wrong results instead of a clear failure. This is exactly how the real
    # build validates headers too: CXX_CLANG_TIDY only ever analyzes .cpp
    # files, and surfaces header findings via --header-filter as a side
    # effect of that -- never by compiling a header standalone. Match that:
    # skip headers with no TU of their own rather than guess.
    """Run clang-tidy on one translation unit and keep findings in the host repo.

    Headers without a compilation database entry are skipped, since they are
    checked through the sources that include them. A non-zero exit with no
    parsed finding is reported as ``compile-error``.
    """
    if (
        filename.endswith(HEADER_EXTENSIONS)
        and str(Path(filename).resolve()) not in compiled_files
    ):
        logging.debug(
            "Skipping standalone check of %s -- has no compile_commands.json "
            "entry (headers aren't their own translation unit); it's covered "
            "via --header-filter when a .cpp that includes it is checked.",
            filename,
        )
        return []
    try:
        tidy_cmd = [
            binary,
            f"-p={build_dir}",
            "-warnings-as-errors=*",
            f"--header-filter={header_filter_regex()}",
        ]
        if config:
            tidy_cmd.append(f"--config-file={config}")
        if clang_tidy_major_version(binary) >= _EXCLUDE_HEADER_FILTER_MIN_MAJOR:
            tidy_cmd.append(f"--exclude-header-filter={EXCLUDE_HEADER_FILTER}")
        tidy_cmd.extend(extra_include_args())
        tidy_cmd.append(filename)
        proc = run_command(tidy_cmd)
    except OSError as err:
        return [
            LintMessage(
                path=filename,
                line=None,
                char=None,
                code="CLANGTIDY",
                severity=LintSeverity.ERROR,
                name="command-failed",
                original=None,
                replacement=None,
                description=(f"Failed due to {err.__class__.__name__}:\n{err}"),
            )
        ]
    stdout_text = proc.stdout.decode()
    lint_messages = []
    root = host_root()
    for match in RESULTS_RE.finditer(stdout_text):
        # clang-tidy reports relative paths from the build directory. Resolve
        # them without changing cwd, which is shared by all worker threads.
        reported_path = Path(match["file"])
        if not reported_path.is_absolute():
            reported_path = build_dir / reported_path
        abs_path = reported_path.resolve()
        if not abs_path.is_relative_to(root):
            continue
        message = LintMessage(
            path=str(abs_path),
            name=match["code"],
            description=match["message"],
            line=int(match["line"]),
            char=int(match["column"])
            if match["column"] is not None and not match["column"].startswith("-")
            else None,
            code="CLANGTIDY",
            severity=severities.get(match["severity"], LintSeverity.ERROR),
            original=None,
            replacement=None,
        )
        lint_messages.append(message)

    # clang-tidy exits non-zero when it couldn't actually compile the file --
    # typically because --build_dir's compile_commands.json has no entry (or a
    # stale one) for it, so it fell back to a bogus command missing include
    # paths (e.g. "<stddef.h> file not found", printed as "Found compiler
    # error(s)." on stderr). Those errors point at system headers, so the
    # host-root filter above silently drops them, which would otherwise
    # report this file as clean when clang-tidy never actually analyzed it --
    # i.e. a real check failure with zero project-code matches is exactly this
    # case, since genuine warnings-as-errors findings in project code would
    # have produced a host-root-matching entry in lint_messages already.
    # Surface it explicitly instead of returning an empty (falsely clean) list.
    if not lint_messages and proc.returncode != 0:
        lint_messages.append(
            LintMessage(
                path=filename,
                line=None,
                char=None,
                code="CLANGTIDY",
                severity=LintSeverity.ERROR,
                name="compile-error",
                original=None,
                replacement=None,
                description=(
                    f"clang-tidy exited {proc.returncode} analyzing this file "
                    f"using {build_dir}/compile_commands.json, with no "
                    "findings attributable to project code -- results are not "
                    "trustworthy. This usually means --build_dir points at a "
                    "stale or narrower build than the files being linted; "
                    "reconfigure/rebuild so compile_commands.json covers this "
                    "file. Raw output:\n\n"
                    + (
                        stdout_text.strip() + "\n" + proc.stderr.decode().strip()
                    ).strip()
                ),
            )
        )

    return lint_messages


def main() -> None:
    """Check the files with clang-tidy in parallel and print JSON messages.

    A missing binary or compilation database is reported as a
    ``command-failed`` message with exit status 0.
    """
    parser = argparse.ArgumentParser(
        description="clang-tidy wrapper linter.",
        fromfile_prefix_chars="@",
    )
    parser.add_argument(
        "--binary",
        required=True,
        help="clang-tidy binary path",
    )
    parser.add_argument(
        "--config",
        help="Use this explicit clang-tidy policy rather than nested configs",
    )
    parser.add_argument(
        "--build-dir",
        "--build_dir",
        default=None,
        help=(
            "Where the compile_commands.json file is located. Gets passed to "
            "clang-tidy -p. Optional: if omitted, or if it doesn't contain a "
            "compile_commands.json, auto-detects the newest top-level build "
            "directory under the host root that has one (build_ninja*, "
            "build, build_*, out, cmake-build-*)."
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

    # Resolved via PATH (shutil.which also validates a literal path such as
    # .lintbin/clang-tidy, checking that exact file rather than searching PATH
    # for it). Using PATH -- rather than a version pinned in
    # s3_init_config.json -- keeps this in lockstep with whatever compiler
    # toolchain actually produced compile_commands.json: clang-tidy's bundled
    # resource-dir/builtin headers are tightly version-coupled to libc++'s
    # internal header chaining, so even a few major versions of drift between
    # a separately pinned clang-tidy and the real build compiler reliably
    # breaks every file with bogus "system header not found" errors.
    resolved_binary = shutil.which(args.binary)
    if resolved_binary is None:
        err_msg = LintMessage(
            path="<none>",
            line=None,
            char=None,
            code="CLANGTIDY",
            severity=LintSeverity.ERROR,
            name="command-failed",
            original=None,
            replacement=None,
            description=(
                f"Could not find clang-tidy binary '{args.binary}' on PATH "
                "(or as a literal file path). Install clang-tidy from the "
                "same LLVM/Clang toolchain used to build this repo so it "
                "resolves on PATH, or pass --binary pointing at a specific "
                "executable."
            ),
        )
        print(json.dumps(err_msg._asdict()), flush=True)
        sys.exit(0)

    build_dir = find_best_build_dir(args.build_dir)
    if build_dir is None:
        err_msg = LintMessage(
            path="<none>",
            line=None,
            char=None,
            code="CLANGTIDY",
            severity=LintSeverity.ERROR,
            name="command-failed",
            original=None,
            replacement=None,
            description=(
                "No directory with a compile_commands.json was found under "
                f"{host_root()}"
                + (
                    f" (and '{args.build_dir}' has none either)"
                    if args.build_dir
                    else ""
                )
                + ". Configure/build first so a compilation database exists."
            ),
        )
        print(json.dumps(err_msg._asdict()), flush=True)
        sys.exit(0)

    logging.info("Using build directory: %s", build_dir)
    abs_build_dir = build_dir.resolve()
    compiled_files = load_compiled_files(abs_build_dir)

    # Get the absolute path to clang-tidy and use this instead of a relative
    # one. The problem here is that os.chdir is per process, and the linter
    # uses it to move between the current directory and the build folder --
    # a relative binary path would break once cwd changes.
    binary_path = os.path.abspath(resolved_binary)
    config_path = str((host_root() / args.config).resolve()) if args.config else None

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=os.cpu_count(),
        thread_name_prefix="Thread",
    ) as executor:
        futures = {
            executor.submit(
                check_file,
                filename,
                binary_path,
                abs_build_dir,
                compiled_files,
                config_path,
            ): filename
            for filename in args.filenames
        }
        for future in concurrent.futures.as_completed(futures):
            try:
                for lint_message in future.result():
                    print(json.dumps(lint_message._asdict()), flush=True)
            except Exception:
                logging.critical('Failed at "%s".', futures[future])
                raise


if __name__ == "__main__":
    main()
