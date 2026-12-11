# 🛠️ lint-tool: Production-Grade Linting Adapters

[![CI](https://github.com/KhwarizmiAnalytix/lint-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/KhwarizmiAnalytix/lint-tool/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/KhwarizmiAnalytix/lint-tool/branch/main/graph/badge.svg)](https://codecov.io/gh/KhwarizmiAnalytix/lint-tool)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: noncommercial or commercial](https://img.shields.io/badge/license-noncommercial%20%2F%20commercial-blue.svg)](LICENSE)
![Status](https://img.shields.io/badge/status-Production%2FStable-brightgreen.svg)

A comprehensive, production-ready linting adapter suite for **C++**, **Python**, **CMake**, and **CI/CD** repositories. Designed for teams that need professional-grade code quality without sacrificing developer experience.

**Developed and maintained by [KhwarizmiAnalytix](https://github.com/KhwarizmiAnalytix)**

## 🎯 Overview

`lint-tool` provides 32 linting adapters that work seamlessly with [lintrunner](https://github.com/pytorch/pytorch/tree/main/tools/linter) to enforce consistent code quality across mixed-language repositories.

### Key Features

✨ **Comprehensive Coverage**
- 5 C++ tools (clang-format, clang-tidy, CMake)
- 6 Python linters (flake8, mypy, ruff, black, pyrefly)
- 4 type/import checkers (docstrings, import validation)
- 4 text quality tools (spell check, whitespace, tabs/spaces)
- 4 configuration validators (editorconfig, pyproject, copyright)
- 5 CI/CD adapters (GitHub Actions, ShellCheck, Bazel)

🚀 **Production-Ready**
- Used in 11+ repositories across KhwarizmiAnalytix ecosystem
- Proven stable on Linux, macOS, Windows
- Comprehensive error handling and reporting
- Graceful degradation when tools unavailable

🔧 **Developer-Friendly**
- Zero configuration for common setups
- Clear error messages with fix suggestions
- Pluggable architecture for custom linters
- Full Python 3.9+ support

## Shared linting policy

`lint-tool policy` distributes the shared linting policy, derived from Logging's
lint configuration, to every repository and rejects divergence. The policy includes the 32 Logging checks plus
`LINT_POLICY`, pinned Python lint dependencies, C++/CMake/editor settings, and
normal/strict Python type-checking settings. Its source and base Logging commit
are recorded in `src/lint_tool/profiles/logging/manifest.json`.

```bash
# Until 2026.12.7 is released, install the implementation from its versioned policy tag.
python -m pip install "lint-tool @ git+https://github.com/KhwarizmiAnalytix/lint-tool.git@linting-policy-v4"

# Preview and apply the shared policy. Review the resulting git diff.
lint-tool policy sync --dry-run ../Logging ../Memory
lint-tool policy sync ../Logging ../Memory

# Check one or many repositories without changing them (exit 1 on any drift).
lint-tool policy check ../Logging ../Memory
lint-tool policy check --json ../Logging ../Memory

# Install the same lint dependencies, then initialize and run the checks.
python -m pip install -r requirements-lint.txt
python Scripts/lint.py --init
python Scripts/lint.py --all-files
```

Synchronization manages only the files listed in the manifest and lint-related
`[tool.*]` tables. It preserves `[project]`, build-system settings, test settings,
and repository-specific `[tool.lint-tool].import-allowlist` dependency metadata.
It removes competing root Ruff/isort/mypy/private-lintrunner configuration files.
It does not format source code, change package Python support, or edit vendored
dependencies. The common Ruff target is Logging's `py312`; Python 3.9+ package
runtime compatibility must still be checked by each package's tests.

The same `.github/workflows/lint-policy.yml` is installed in every repository.
It checks the **entire** policy on every push and pull request and reports
removing a check, changing a tool version, adding a lint override, or modifying
a formatter configuration. The job is advisory (`continue-on-error`): drift is
shown in the run but does not fail CI. It checks policy consistency; existing source analysis
and compilation jobs remain responsible for source findings. `LINT_POLICY`
also reports drift through the normal lintrunner JSON protocol. Use
`lint-tool policy run . -- --all-files` to check policy before invoking lintrunner;
this explicitly selects `.lintrunner.toml` without private overrides.

The shared clang-format, clang-tidy, Ruff, Flake8, and import-formatting commands
select the root policy explicitly. Nested configuration files cannot weaken a
shared run. Backend-specific clang-tidy crash workarounds in nested files are
therefore bypassed by this runner; use a working LLVM/compiler pair and validate
backend analysis separately when upgrading LLVM.

All shared commands use `lint_tool.launcher`. Its Windows handling is migrated
from LinearAlgebra: plain/relative tool paths, Git-normalized line endings,
portable diagnostic parsing, executable-bit checks, and pinned binary installs.
Other platforms execute the adapters directly. Adapter APIs remain available
for repositories that have not adopted the shared policy.

clang-tidy needs a first-party compilation database and an installed matching
LLVM toolchain. Tools that need external binaries report their prerequisites;
configuration consistency does not mean an existing source tree passes all
checks. Existing copyright/license notices are preserved by synchronization.

To update the standard, change Logging first, copy the changed managed files
and tool tables into the packaged profile, update the profile version/provenance,
run the tests, and release `lint-tool`. Then run `policy sync` in consumers.
The shared CI bootstrap uses the versioned Git tag `linting-policy-v4`, so it
does not depend on a mutable development branch or an unpublished PyPI version.
Publish future policy snapshots under new tags and synchronize consumers together.

### Logging reference maintenance

The initial shared snapshot retains Logging's check policies, with corrections
needed to run them uniformly: PYFMT installs Ruff/isort/usort, PYPIDEP uses a
working dependency adapter, and all Python lint tools have exact versions.
Flake8 uses the same 88-column width as Logging's Python formatter.
Source patterns cover C++ test/CUDA/Objective-C++ files and both `ThirdParty/`
and `third_party/` are excluded. clang-format infers the input language so the
same style works on Objective-C++. Type-checker roots include package sources
as well as build scripts. First-party modules and declared installed Python
dependencies are recognized by the same import rule in every host.

## Dual licence for all repositories

`lint-tool license` applies one noncommercial/commercial dual licence across
repositories: `PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial`.

```bash
lint-tool license sync --dry-run ../Logging   # preview
lint-tool license sync ../Logging ../Memory   # apply, then review the git diff
lint-tool license check ../Logging            # exit 1 if anything is out of date
```

It writes `LICENSE` and `LICENSES/`, per-file SPDX headers, the README licence
block, and the `pyproject.toml` licence field. The holder, years, contact and
licence identifiers are set once in
`src/lint_tool/profiles/license/license.toml`.

Files carrying another party's notice are left unchanged and reported as notes.
The tool cannot detect copied code that carries no notice, so record such files
in the repository's optional `.license.toml`:

```toml
hold = "reason"                       # change nothing in this repository
exclude = ["include/vendor_code/*"]   # third-party files to leave alone
appendix = ["LICENSES/VTK.txt"]       # third-party terms appended to LICENSE

[mixed]                               # our changes on top of permissive code
"include/types/half.h" = "BSD-3-Clause AND MIT"
```

## 📦 Installation

### From PyPI (Recommended)

```bash
pip install lint-tool
```

### From Source

```bash
git clone https://github.com/KhwarizmiAnalytix/lint-tool.git
cd lint-tool
pip install -e .
pip install -e ".[test]"  # for development
```

## 🚀 Quick Start

### 1. Create `.lintrunner.toml` in your repository root

```toml
[[linter]]
code = 'CLANGFORMAT'
include_patterns = ['**/*.cpp', '**/*.h']
exclude_patterns = ['ThirdParty/**', 'build/**']
init_command = [
    'python3', '-m', 'lint_tool.adapters.pip_init',
    '--dry-run={{DRYRUN}}',
    'clang-format==19.1.4',
]
command = [
    'python3', '-m', 'lint_tool.adapters.clangformat_linter',
    '--binary=.lintbin/clang-format',
    '--', '@{{PATHSFILE}}',
]
is_formatter = true

[[linter]]
code = 'CODESPELL'
include_patterns = ['**']
exclude_patterns = ['ThirdParty/**', '.git/**', 'build/**']
command = [
    'python3', '-m', 'lint_tool.adapters.codespell_linter',
    '--', '@{{PATHSFILE}}',
]
```

### 2. Run lintrunner

```bash
# Install lintrunner
pip install lintrunner

# Run all linters
lintrunner lint

# Run specific linter
lintrunner lint CLANGFORMAT

# Format fixable issues
lintrunner format
```

### 3. Integrate with CI/CD

```bash
# GitHub Actions, GitLab CI, Jenkins, etc.
lintrunner lint --all-files
```

## 📋 Available Adapters (32 Total)

### C++ Tools

| Adapter | Purpose | Requires |
|---------|---------|----------|
| **CLANGFORMAT** | Code formatting | clang-format binary |
| **CLANGTIDY** | Static analysis | clang-tidy binary |
| **CMAKE** | CMake linting | cmake binary |
| **CMAKEFORMAT** | CMake formatting | cmake-format |
| **CMAKE_MINIMUM_REQUIRED** | Version checking | none |

### Python Linting

| Adapter | Purpose | Requires |
|---------|---------|----------|
| **FLAKE8** | PEP 8 compliance | flake8 |
| **MYPY** | Type checking | mypy |
| **MYPYSTRICT** | Strict types | mypy |
| **RUFF** | Fast Python lint | ruff |
| **PYFMT** | Code formatting | black |
| **PYREFLY** | Advanced analysis | pyrefly |

### Type & Import Checking

| Adapter | Purpose | Requires |
|---------|---------|----------|
| **IMPORT_LINTER** | Import validation | lint-import-linter |
| **DOCSTRING_LINTER** | Docstring checking | pydocstyle |
| **TYPEIGNORE** | Ignore tracking | none |
| **TYPENOSKIP** | Skip validation | none |

### Text Quality

| Adapter | Purpose | Format |
|---------|---------|--------|
| **CODESPELL** | Spell checking | yes |
| **NEWLINE** | Line endings | yes |
| **SPACES** | Trailing spaces | yes |
| **TABS** | Tab detection | yes |

### Configuration

| Adapter | Purpose | Validates |
|---------|---------|-----------|
| **EDITORCONFIG** | Editor config | .editorconfig |
| **PYPROJECT** | Python config | pyproject.toml |
| **TPINCLUDE** | Include paths | C++ includes |
| **COPYRIGHT** | Headers | Copyright notices |

### CI/CD & Scripts

| Adapter | Purpose | Requires |
|---------|---------|----------|
| **GHA** | GitHub Actions | none |
| **ACTIONLINT** | Action linting | actionlint |
| **SHELLCHECK** | Shell scripts | shellcheck |
| **EXEC** | Executable checks | none |
| **BAZEL_LINTER** | Bazel files | buildifier |

### Specialized

| Adapter | Purpose | Type |
|---------|---------|------|
| **ROOT_LOGGING** | Logger validation | custom |
| **NOQA** | Suppression tracking | custom |
| **PYPIDEP** | Dependency checking | custom |
| **LINTRUNNER_VERSION** | Version tracking | custom |

## 📖 Configuration Guide

### Minimal Setup (6 checks)

```toml
# .lintrunner.toml - Recommended starting point

[[linter]]
code = 'CLANGFORMAT'
include_patterns = ['include/**/*.h', 'include/**/*.cpp']
exclude_patterns = ['ThirdParty/**']
command = ['python3', '-m', 'lint_tool.adapters.clangformat_linter', '--', '@{{PATHSFILE}}']

[[linter]]
code = 'CMAKE'
include_patterns = ['CMakeLists.txt', '**/*.cmake']
exclude_patterns = ['ThirdParty/**']
command = ['python3', '-m', 'lint_tool.adapters.cmake_linter', '--', '@{{PATHSFILE}}']

[[linter]]
code = 'CMAKEFORMAT'
include_patterns = ['CMakeLists.txt']
command = ['python3', '-m', 'lint_tool.adapters.cmake_format_linter', '--', '@{{PATHSFILE}}']
is_formatter = true

[[linter]]
code = 'EDITORCONFIG'
include_patterns = ['**']
command = ['python3', '-m', 'lint_tool.adapters.editorconfig_checker_linter', '--', '@{{PATHSFILE}}']

[[linter]]
code = 'NEWLINE'
include_patterns = ['**']
exclude_patterns = ['ThirdParty/**', 'build/**', '**/*.png']
command = ['python3', '-m', 'lint_tool.adapters.newlines_linter', '--', '@{{PATHSFILE}}']
is_formatter = true

[[linter]]
code = 'CODESPELL'
include_patterns = ['**']
exclude_patterns = ['ThirdParty/**', 'build/**', '.git/**']
command = ['python3', '-m', 'lint_tool.adapters.codespell_linter', '--', '@{{PATHSFILE}}']
```

### Comprehensive Setup (32 checks)

See [FULL_CONFIGURATION.md](./docs/FULL_CONFIGURATION.md) for a complete example with all 32 checks.

## 🔍 Usage Examples

### Run specific linter

```bash
lintrunner lint CLANGFORMAT
```

### Run all linters on changed files

```bash
lintrunner lint
```

### Format fixable issues

```bash
lintrunner format
```

### Dry run (no changes)

```bash
DRYRUN=1 lintrunner lint
```

### Get help for specific adapter

```bash
python3 -m lint_tool.adapters.ruff_linter --help
```

## 🛠️ Advanced Topics

### Custom Adapters

See [ADAPTER_DEVELOPMENT.md](./docs/ADAPTER_DEVELOPMENT.md) for creating custom linting adapters.

### Environment Variables

- `LINTRUNNER_HOST_ROOT` - Override repository root detection
- `DRYRUN` - Set to 1 for dry-run mode (no changes)
- Tool-specific: `CLANG_TIDY_ARGS`, `RUFF_ARGS`, etc.

### Configuration Priority

1. Command-line flags
2. Environment variables
3. `.lintrunner.toml` settings
4. Tool-specific config files (.clang-format, pyproject.toml)
5. Defaults

## 🐛 Troubleshooting

### Tool not found

```bash
# Problem: clang-format not in PATH
# Solution: Specify binary path in init_command
init_command = [
    'python3', '-m', 'lint_tool.adapters.s3_init',
    '--linter=clang-format',
    '--output-dir=.lintbin',
]
command = [
    'python3', '-m', 'lint_tool.adapters.clangformat_linter',
    '--binary=.lintbin/clang-format',
    '--', '@{{PATHSFILE}}',
]
```

### Permission denied on cached tools

```bash
# Problem: stale cache
# Solution: Clear and rebuild
rm -rf .lintbin/
lintrunner lint --all-files
```

### Python version conflicts

```bash
# Ensure Python 3.9+
python3 --version

# Use venv
python3 -m venv .venv
source .venv/bin/activate
pip install lint-tool
```

## 🧪 Testing

```bash
# Run test suite
pytest tests/

# Run with coverage
pytest --cov=lint_tool tests/

# Test specific adapter
pytest tests/ -k test_clangformat
```

## 📚 Documentation

- [Adapter Reference](./docs/ADAPTERS.md) - Detailed documentation for each adapter
- [Configuration Guide](./docs/CONFIGURATION.md) - Setup examples and best practices
- [Developer Guide](./docs/DEVELOPMENT.md) - Building and testing custom adapters
- [Troubleshooting](./docs/TROUBLESHOOTING.md) - Common issues and solutions
- [API Reference](./docs/API.md) - Programmatic usage

## 🤝 Contributing

We welcome contributions! Please see [CONTRIBUTING.md](./CONTRIBUTING.md) for guidelines.

### Development Setup

```bash
git clone https://github.com/KhwarizmiAnalytix/lint-tool.git
cd lint-tool
pip install -e ".[test]"
pytest tests/
```

### Running pre-commit checks

```bash
lintrunner lint
ruff check .
mypy src/
```

## 📄 License

<!-- license:begin (managed by lint-tool license) -->
Dual licensed:

- **Free for noncommercial use**, including research, study and academic work, under [PolyForm-Noncommercial-1.0.0](LICENSE).
- **Commercial use requires a commercial licence** from XSigma: <licensing@xsigma.co.uk>.

Third-party material keeps its own licence.
<!-- license:end -->

## 🔗 Links

- **GitHub:** https://github.com/KhwarizmiAnalytix/lint-tool
- **PyPI:** https://pypi.org/project/lint-tool/
- **Issues:** https://github.com/KhwarizmiAnalytix/lint-tool/issues
- **Discussions:** https://github.com/KhwarizmiAnalytix/lint-tool/discussions

## 🙋 Support

- **Questions?** Open a [GitHub Discussion](https://github.com/KhwarizmiAnalytix/lint-tool/discussions)
- **Bug Report?** File a [GitHub Issue](https://github.com/KhwarizmiAnalytix/lint-tool/issues)
- **Security?** See [SECURITY.md](./SECURITY.md)

---

**Made with ❤️ by [KhwarizmiAnalytix](https://github.com/KhwarizmiAnalytix)**
Professional linting for professional code.
