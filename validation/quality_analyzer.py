from __future__ import annotations

import ast
import re
from dataclasses import (
    asdict,
    dataclass,
    field,
)
from pathlib import Path
from typing import Any


MAX_FILES = 500
MAX_FILE_SIZE = 500_000

IGNORED_DIRECTORIES = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "coverage",
}

SCANNED_EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".html",
    ".css",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
}

SEVERITY_PENALTIES = {
    "critical": 25,
    "high": 15,
    "medium": 7,
    "low": 2,
}


@dataclass(frozen=True)
class QualityIssue:
    code: str
    severity: str
    category: str
    file: str
    line: int
    message: str
    recommendation: str


@dataclass
class QualityReport:
    project_directory: str

    score: int
    grade: str

    scanned_files: int
    total_lines: int
    test_files: int

    language_counts: dict[
        str,
        int,
    ] = field(
        default_factory=dict
    )

    severity_counts: dict[
        str,
        int,
    ] = field(
        default_factory=dict
    )

    issues: list[
        QualityIssue
    ] = field(
        default_factory=list
    )

    passed: bool = True

    def to_dict(
        self,
    ) -> dict[str, Any]:
        return asdict(self)


class PythonSecurityVisitor(
    ast.NodeVisitor
):
    def __init__(
        self,
        file_path: str,
    ) -> None:
        self.file_path = file_path

        self.issues: list[
            QualityIssue
        ] = []

    def _add_issue(
        self,
        code: str,
        severity: str,
        category: str,
        line: int,
        message: str,
        recommendation: str,
    ) -> None:
        self.issues.append(
            QualityIssue(
                code=code,
                severity=severity,
                category=category,
                file=self.file_path,
                line=max(line, 1),
                message=message,
                recommendation=(
                    recommendation
                ),
            )
        )

    def visit_Call(
        self,
        node: ast.Call,
    ) -> None:
        call_name = self._call_name(
            node.func
        )

        if call_name in {
            "eval",
            "builtins.eval",
        }:
            self._add_issue(
                code="PY-EVAL",
                severity="high",
                category="security",
                line=node.lineno,
                message=(
                    "Dynamic eval() execution "
                    "was detected."
                ),
                recommendation=(
                    "Replace eval() with explicit "
                    "parsing or a restricted "
                    "implementation."
                ),
            )

        if call_name in {
            "exec",
            "builtins.exec",
        }:
            self._add_issue(
                code="PY-EXEC",
                severity="high",
                category="security",
                line=node.lineno,
                message=(
                    "Dynamic exec() execution "
                    "was detected."
                ),
                recommendation=(
                    "Avoid executing dynamically "
                    "generated Python code."
                ),
            )

        if call_name in {
            "os.system",
            "subprocess.call",
            "subprocess.run",
            "subprocess.Popen",
            "subprocess.check_call",
            "subprocess.check_output",
        }:
            shell_enabled = any(
                keyword.arg == "shell"
                and isinstance(
                    keyword.value,
                    ast.Constant,
                )
                and keyword.value.value
                is True
                for keyword in node.keywords
            )

            if (
                call_name == "os.system"
                or shell_enabled
            ):
                self._add_issue(
                    code="PY-SHELL",
                    severity="high",
                    category="security",
                    line=node.lineno,
                    message=(
                        "Potentially unsafe shell "
                        "command execution was "
                        "detected."
                    ),
                    recommendation=(
                        "Use subprocess with an "
                        "argument list and keep "
                        "shell=False."
                    ),
                )

        if call_name in {
            "pickle.load",
            "pickle.loads",
        }:
            self._add_issue(
                code="PY-PICKLE",
                severity="high",
                category="security",
                line=node.lineno,
                message=(
                    "Unsafe pickle deserialization "
                    "was detected."
                ),
                recommendation=(
                    "Use JSON or another safe "
                    "serialization format for "
                    "untrusted data."
                ),
            )

        if call_name == "yaml.load":
            uses_safe_loader = any(
                keyword.arg == "Loader"
                and self._call_name(
                    keyword.value
                ).endswith(
                    "SafeLoader"
                )
                for keyword in node.keywords
            )

            if not uses_safe_loader:
                self._add_issue(
                    code="PY-YAML-LOAD",
                    severity="high",
                    category="security",
                    line=node.lineno,
                    message=(
                        "yaml.load() is used "
                        "without SafeLoader."
                    ),
                    recommendation=(
                        "Use yaml.safe_load() or "
                        "yaml.SafeLoader."
                    ),
                )

        if call_name.startswith(
            "requests."
        ):
            verify_disabled = any(
                keyword.arg == "verify"
                and isinstance(
                    keyword.value,
                    ast.Constant,
                )
                and keyword.value.value
                is False
                for keyword in node.keywords
            )

            if verify_disabled:
                self._add_issue(
                    code="PY-TLS-VERIFY",
                    severity="medium",
                    category="security",
                    line=node.lineno,
                    message=(
                        "TLS certificate "
                        "verification is disabled."
                    ),
                    recommendation=(
                        "Keep verify=True for "
                        "HTTPS requests."
                    ),
                )

        super().generic_visit(node)

    def visit_ExceptHandler(
        self,
        node: ast.ExceptHandler,
    ) -> None:
        if node.type is None:
            self._add_issue(
                code="PY-BARE-EXCEPT",
                severity="low",
                category="quality",
                line=node.lineno,
                message=(
                    "A bare except clause was "
                    "detected."
                ),
                recommendation=(
                    "Catch specific exception "
                    "types."
                ),
            )

        super().generic_visit(node)

    @staticmethod
    def _call_name(
        node: ast.AST,
    ) -> str:
        if isinstance(
            node,
            ast.Name,
        ):
            return node.id

        if isinstance(
            node,
            ast.Attribute,
        ):
            parent = (
                PythonSecurityVisitor
                ._call_name(
                    node.value
                )
            )

            if parent:
                return (
                    f"{parent}."
                    f"{node.attr}"
                )

            return node.attr

        return ""


SECRET_PATTERN = re.compile(
    r"""(?ix)
    \b(
        api[_-]?key
        |secret
        |password
        |passwd
        |access[_-]?token
        |private[_-]?key
    )
    \b
    \s*
    [:=]
    \s*
    ["']
    (?!change[-_]?me|example|sample|placeholder|your[-_])
    [^"'\n]{8,}
    ["']
    """
)

JAVASCRIPT_PATTERNS: list[
    tuple[
        re.Pattern[str],
        str,
        str,
        str,
        str,
    ]
] = [
    (
        re.compile(
            r"\beval\s*\("
        ),
        "JS-EVAL",
        "high",
        (
            "JavaScript eval() execution "
            "was detected."
        ),
        (
            "Replace eval() with explicit "
            "parsing or normal functions."
        ),
    ),
    (
        re.compile(
            r"\.innerHTML\s*="
        ),
        "JS-INNER-HTML",
        "medium",
        (
            "Direct innerHTML assignment "
            "was detected."
        ),
        (
            "Use safe DOM APIs or sanitize "
            "the content before insertion."
        ),
    ),
    (
        re.compile(
            r"dangerouslySetInnerHTML"
        ),
        "REACT-DANGEROUS-HTML",
        "medium",
        (
            "dangerouslySetInnerHTML was "
            "detected."
        ),
        (
            "Avoid raw HTML or sanitize it "
            "using a trusted sanitizer."
        ),
    ),
    (
        re.compile(
            r"\bchild_process"
            r"\s*\.\s*exec\s*\("
        ),
        "JS-SHELL",
        "high",
        (
            "Node.js shell command execution "
            "was detected."
        ),
        (
            "Use execFile or spawn with a "
            "validated argument list."
        ),
    ),
]


def _is_test_file(
    relative_path: Path,
) -> bool:
    parts = [
        part.lower()
        for part in relative_path.parts
    ]

    file_name = (
        relative_path.name.lower()
    )

    return (
        "tests" in parts
        or file_name.startswith(
            "test_"
        )
        or file_name.endswith(
            "_test.py"
        )
        or file_name in {
            "test.py",
            "tests.py",
        }
    )


def _language_for_extension(
    extension: str,
) -> str:
    languages = {
        ".py": "Python",
        ".js": "JavaScript",
        ".jsx": "JavaScript JSX",
        ".ts": "TypeScript",
        ".tsx": "TypeScript TSX",
        ".html": "HTML",
        ".css": "CSS",
        ".json": "JSON",
        ".yaml": "YAML",
        ".yml": "YAML",
        ".toml": "TOML",
    }

    return languages.get(
        extension,
        "Other",
    )


def _line_number(
    content: str,
    position: int,
) -> int:
    return (
        content.count(
            "\n",
            0,
            position,
        )
        + 1
    )


def _scan_python(
    relative_path: str,
    content: str,
) -> list[QualityIssue]:
    try:
        tree = ast.parse(
            content,
            filename=relative_path,
        )

    except SyntaxError as error:
        return [
            QualityIssue(
                code="PY-SYNTAX",
                severity="critical",
                category="correctness",
                file=relative_path,
                line=error.lineno or 1,
                message=(
                    "Python syntax error: "
                    f"{error.msg}"
                ),
                recommendation=(
                    "Correct the Python syntax "
                    "before execution."
                ),
            )
        ]

    visitor = PythonSecurityVisitor(
        relative_path
    )

    visitor.visit(tree)

    return visitor.issues


def _scan_text_patterns(
    relative_path: str,
    content: str,
    extension: str,
) -> list[QualityIssue]:
    issues: list[
        QualityIssue
    ] = []

    for match in SECRET_PATTERN.finditer(
        content
    ):
        issues.append(
            QualityIssue(
                code="HARDCODED-SECRET",
                severity="critical",
                category="security",
                file=relative_path,
                line=_line_number(
                    content,
                    match.start(),
                ),
                message=(
                    "A possible hardcoded secret "
                    "was detected."
                ),
                recommendation=(
                    "Load secrets from environment "
                    "variables or a secret manager."
                ),
            )
        )

    if extension in {
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
    }:
        for (
            pattern,
            code,
            severity,
            message,
            recommendation,
        ) in JAVASCRIPT_PATTERNS:
            for match in pattern.finditer(
                content
            ):
                issues.append(
                    QualityIssue(
                        code=code,
                        severity=severity,
                        category="security",
                        file=relative_path,
                        line=_line_number(
                            content,
                            match.start(),
                        ),
                        message=message,
                        recommendation=(
                            recommendation
                        ),
                    )
                )

    return issues


def _calculate_score(
    issues: list[QualityIssue],
) -> int:
    score = 100

    for issue in issues:
        score -= (
            SEVERITY_PENALTIES.get(
                issue.severity,
                1,
            )
        )

    return max(
        0,
        min(100, score),
    )


def _grade_for_score(
    score: int,
) -> str:
    if score >= 90:
        return "A"

    if score >= 80:
        return "B"

    if score >= 70:
        return "C"

    if score >= 60:
        return "D"

    return "F"


def analyze_project_quality(
    project_directory: str | Path,
) -> QualityReport:
    root = Path(
        project_directory
    ).resolve()

    if not root.exists():
        raise ValueError(
            "Project directory does not exist: "
            f"{root}"
        )

    if not root.is_dir():
        raise ValueError(
            "Project path is not a directory: "
            f"{root}"
        )

    issues: list[
        QualityIssue
    ] = []

    scanned_files = 0
    total_lines = 0
    test_files = 0

    language_counts: dict[
        str,
        int,
    ] = {}

    for file_path in sorted(
        root.rglob("*")
    ):
        if not file_path.is_file():
            continue

        relative_path = (
            file_path.relative_to(
                root
            )
        )

        if any(
            part.lower()
            in IGNORED_DIRECTORIES
            for part in relative_path.parts
        ):
            continue

        extension = (
            file_path.suffix.lower()
        )

        if (
            extension
            not in SCANNED_EXTENSIONS
        ):
            continue

        if (
            file_path.stat().st_size
            > MAX_FILE_SIZE
        ):
            issues.append(
                QualityIssue(
                    code="FILE-TOO-LARGE",
                    severity="low",
                    category="maintainability",
                    file=(
                        relative_path
                        .as_posix()
                    ),
                    line=1,
                    message=(
                        "File was skipped because "
                        "it exceeds the scanner "
                        "size limit."
                    ),
                    recommendation=(
                        "Split very large files into "
                        "smaller modules."
                    ),
                )
            )

            continue

        try:
            content = file_path.read_text(
                encoding="utf-8"
            )

        except (
            UnicodeDecodeError,
            OSError,
        ):
            continue

        scanned_files += 1

        if scanned_files > MAX_FILES:
            raise ValueError(
                "Project contains too many "
                "files for quality analysis."
            )

        line_count = (
            len(content.splitlines())
        )

        total_lines += line_count

        if _is_test_file(
            relative_path
        ):
            test_files += 1

        language = (
            _language_for_extension(
                extension
            )
        )

        language_counts[language] = (
            language_counts.get(
                language,
                0,
            )
            + 1
        )

        relative_text = (
            relative_path.as_posix()
        )

        if extension == ".py":
            issues.extend(
                _scan_python(
                    relative_path=(
                        relative_text
                    ),
                    content=content,
                )
            )

        issues.extend(
            _scan_text_patterns(
                relative_path=(
                    relative_text
                ),
                content=content,
                extension=extension,
            )
        )

    severity_counts = {
        "critical": 0,
        "high": 0,
        "medium": 0,
        "low": 0,
    }

    for issue in issues:
        severity_counts[
            issue.severity
        ] = (
            severity_counts.get(
                issue.severity,
                0,
            )
            + 1
        )

    score = _calculate_score(
        issues
    )

    passed = (
        severity_counts["critical"]
        == 0
        and severity_counts["high"]
        == 0
    )

    issues.sort(
        key=lambda issue: (
            {
                "critical": 0,
                "high": 1,
                "medium": 2,
                "low": 3,
            }.get(
                issue.severity,
                4,
            ),
            issue.file,
            issue.line,
        )
    )

    return QualityReport(
        project_directory=str(root),
        score=score,
        grade=_grade_for_score(
            score
        ),
        scanned_files=scanned_files,
        total_lines=total_lines,
        test_files=test_files,
        language_counts=(
            language_counts
        ),
        severity_counts=(
            severity_counts
        ),
        issues=issues,
        passed=passed,
    )