import logging
from pathlib import Path

from codeforge.analysis.models import (
    DependencySummary,
    DetectedFramework,
    LanguageStat,
)

logger = logging.getLogger(__name__)

SUFFIX_TO_LANGUAGE = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".cs": "C#",
    ".go": "Go",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".php": "PHP",
    ".c": "C",
    ".h": "C/C++ Header",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++ Header",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sass": "Sass",
    ".less": "Less",
    ".sql": "SQL",
}


def detect_languages(repo_root: Path, file_paths: list[str]) -> dict[str, LanguageStat]:
    """Computes language distribution across all discovered files with line counts and percentages."""
    lang_files: dict[str, list[str]] = {}
    lang_lines: dict[str, int] = {}
    total_lines = 0

    for rel_path in file_paths:
        suffix = Path(rel_path).suffix.lower()
        lang = SUFFIX_TO_LANGUAGE.get(suffix)
        if not lang:
            continue

        lang_files.setdefault(lang, []).append(rel_path)

        # Count lines safely
        full_path = repo_root / rel_path
        lines_in_file = 0
        try:
            with open(full_path, "rb") as f:
                lines_in_file = sum(1 for _ in f)
        except Exception:
            lines_in_file = 0

        lang_lines[lang] = lang_lines.get(lang, 0) + lines_in_file
        total_lines += lines_in_file

    stats: dict[str, LanguageStat] = {}
    total_counted_lines = max(total_lines, 1)

    for lang, files in sorted(lang_files.items(), key=lambda x: len(x[1]), reverse=True):
        count = len(files)
        lines = lang_lines.get(lang, 0)
        pct = round((lines / total_counted_lines) * 100.0, 2) if total_lines > 0 else round((count / len(file_paths)) * 100.0, 2)
        stats[lang] = LanguageStat(
            name=lang,
            file_count=count,
            total_lines=lines,
            percentage=pct,
        )

    return stats


def detect_frameworks(
    file_paths: list[str], dependency_summary: DependencySummary
) -> list[DetectedFramework]:
    """
    Detects frameworks, test runners, and technology signatures based on
    concrete manifest dependencies, configuration files, and directory signatures.
    """
    dep_names = {d.name.lower(): d for d in dependency_summary.dependencies}
    file_set = set(file_paths)
    frameworks: list[DetectedFramework] = []

    def has_file(target: str) -> bool:
        return target in file_set or any(Path(p).name == target for p in file_paths)

    def get_dep(prefix: str):
        prefix_low = prefix.lower()
        for k, v in dep_names.items():
            if k == prefix_low or k.startswith(prefix_low):
                return v
        return None

    def has_dep(prefix: str) -> bool:
        return get_dep(prefix) is not None

    # ==========================================
    # Python Ecosystem
    # ==========================================
    # Django
    django_ev: list[str] = []
    django_d = get_dep("django")
    if django_d:
        django_ev.append(f"Declared dependency: {django_d.name}")
    if has_file("manage.py"):
        django_ev.append("File signature: manage.py")
    if django_ev:
        frameworks.append(
            DetectedFramework(
                name="Django",
                category="web",
                confidence=0.98 if len(django_ev) > 1 else 0.90,
                evidence=django_ev,
            )
        )

    # Flask
    flask_d = get_dep("flask")
    if flask_d:
        frameworks.append(
            DetectedFramework(
                name="Flask",
                category="web",
                confidence=0.95,
                evidence=[f"Declared dependency: {flask_d.name}"],
            )
        )

    # FastAPI
    fastapi_d = get_dep("fastapi")
    if fastapi_d:
        frameworks.append(
            DetectedFramework(
                name="FastAPI",
                category="web",
                confidence=0.95,
                evidence=[f"Declared dependency: {fastapi_d.name}"],
            )
        )

    # Pytest
    pytest_ev: list[str] = []
    pytest_d = get_dep("pytest")
    if pytest_d:
        pytest_ev.append(f"Declared dependency: {pytest_d.name}")
    if has_file("conftest.py"):
        pytest_ev.append("Configuration file: conftest.py")
    if has_file("pytest.ini"):
        pytest_ev.append("Configuration file: pytest.ini")
    if any("[tool.pytest" in Path(p).name for p in file_paths):
        pytest_ev.append("pyproject.toml tool.pytest table")
    if pytest_ev:
        frameworks.append(
            DetectedFramework(
                name="pytest",
                category="testing",
                confidence=0.98 if len(pytest_ev) > 1 else 0.90,
                evidence=pytest_ev,
            )
        )

    # ==========================================
    # JavaScript / TypeScript Ecosystem
    # ==========================================
    # Angular
    angular_ev: list[str] = []
    if has_dep("@angular/core") or has_dep("@angular/cli"):
        angular_ev.append("package.json dependency: @angular/*")
    if has_file("angular.json"):
        angular_ev.append("Configuration file: angular.json")
    if angular_ev:
        frameworks.append(
            DetectedFramework(
                name="Angular",
                category="frontend",
                confidence=0.98,
                evidence=angular_ev,
            )
        )

    # React
    react_ev: list[str] = []
    react_d = get_dep("react")
    if react_d:
        react_ev.append(f"package.json dependency: {react_d.name}")
    if any(p.endswith((".jsx", ".tsx")) for p in file_paths):
        react_ev.append("JSX/TSX component files present")
    if react_ev:
        frameworks.append(
            DetectedFramework(
                name="React",
                category="frontend",
                confidence=0.95 if react_d else 0.80,
                evidence=react_ev,
            )
        )

    # Next.js
    next_ev: list[str] = []
    if has_dep("next"):
        next_ev.append("package.json dependency: next")
    if has_file("next.config.js") or has_file("next.config.ts") or has_file("next.config.mjs"):
        next_ev.append("Configuration file: next.config.*")
    if next_ev:
        frameworks.append(
            DetectedFramework(
                name="Next.js",
                category="framework",
                confidence=0.98,
                evidence=next_ev,
            )
        )

    # Vue
    vue_ev: list[str] = []
    if has_dep("vue"):
        vue_ev.append("package.json dependency: vue")
    if any(p.endswith(".vue") for p in file_paths):
        vue_ev.append(".vue single-file components present")
    if vue_ev:
        frameworks.append(
            DetectedFramework(
                name="Vue",
                category="frontend",
                confidence=0.95,
                evidence=vue_ev,
            )
        )

    # NestJS
    nest_ev: list[str] = []
    if has_dep("@nestjs/core"):
        nest_ev.append("package.json dependency: @nestjs/core")
    if has_file("nest-cli.json"):
        nest_ev.append("Configuration file: nest-cli.json")
    if nest_ev:
        frameworks.append(
            DetectedFramework(
                name="NestJS",
                category="backend",
                confidence=0.98,
                evidence=nest_ev,
            )
        )

    # Jest
    jest_ev: list[str] = []
    if has_dep("jest"):
        jest_ev.append("package.json dependency: jest")
    if has_file("jest.config.js") or has_file("jest.config.ts"):
        jest_ev.append("Configuration file: jest.config.*")
    if any("jest" in s for s in dependency_summary.scripts.values()):
        jest_ev.append("package.json script references jest")
    if jest_ev:
        frameworks.append(
            DetectedFramework(
                name="Jest",
                category="testing",
                confidence=0.95,
                evidence=jest_ev,
            )
        )

    # Vitest
    vitest_ev: list[str] = []
    if has_dep("vitest"):
        vitest_ev.append("package.json dependency: vitest")
    if has_file("vitest.config.js") or has_file("vitest.config.ts"):
        vitest_ev.append("Configuration file: vitest.config.*")
    if vitest_ev:
        frameworks.append(
            DetectedFramework(
                name="Vitest",
                category="testing",
                confidence=0.95,
                evidence=vitest_ev,
            )
        )

    # Playwright
    playwright_ev: list[str] = []
    if has_dep("@playwright/test") or has_dep("playwright"):
        playwright_ev.append("package.json dependency: playwright")
    if has_file("playwright.config.js") or has_file("playwright.config.ts"):
        playwright_ev.append("Configuration file: playwright.config.*")
    if playwright_ev:
        frameworks.append(
            DetectedFramework(
                name="Playwright",
                category="testing",
                confidence=0.95,
                evidence=playwright_ev,
            )
        )

    # Cypress
    cypress_ev: list[str] = []
    if has_dep("cypress"):
        cypress_ev.append("package.json dependency: cypress")
    if has_file("cypress.config.js") or has_file("cypress.config.ts"):
        cypress_ev.append("Configuration file: cypress.config.*")
    if cypress_ev:
        frameworks.append(
            DetectedFramework(
                name="Cypress",
                category="testing",
                confidence=0.95,
                evidence=cypress_ev,
            )
        )

    # Node.js Ecosystem
    if has_file("package.json"):
        frameworks.append(
            DetectedFramework(
                name="Node.js",
                category="runtime",
                confidence=0.95,
                evidence=["Manifest: package.json present"],
            )
        )

    # ==========================================
    # Java Ecosystem
    # ==========================================
    # Spring
    spring_ev: list[str] = []
    if has_dep("org.springframework") or has_dep("spring-boot"):
        spring_ev.append("Maven/Gradle dependency: Spring Framework / Spring Boot")
    if spring_ev:
        frameworks.append(
            DetectedFramework(
                name="Spring",
                category="backend",
                confidence=0.98,
                evidence=spring_ev,
            )
        )

    # Maven
    if has_file("pom.xml") or has_file("mvnw"):
        frameworks.append(
            DetectedFramework(
                name="Maven",
                category="build",
                confidence=0.99,
                evidence=["Build manifest: pom.xml / mvnw wrapper"],
            )
        )

    # Gradle
    if has_file("build.gradle") or has_file("build.gradle.kts") or has_file("gradlew"):
        frameworks.append(
            DetectedFramework(
                name="Gradle",
                category="build",
                confidence=0.99,
                evidence=["Build manifest: build.gradle / gradlew wrapper"],
            )
        )

    # ==========================================
    # Rust & Go Ecosystems
    # ==========================================
    if has_file("Cargo.toml"):
        frameworks.append(
            DetectedFramework(
                name="Cargo",
                category="build",
                confidence=0.99,
                evidence=["Cargo.toml manifest present"],
            )
        )

    if has_file("go.mod"):
        frameworks.append(
            DetectedFramework(
                name="Go Modules",
                category="build",
                confidence=0.99,
                evidence=["go.mod manifest present"],
            )
        )

    return sorted(frameworks, key=lambda f: f.name)
