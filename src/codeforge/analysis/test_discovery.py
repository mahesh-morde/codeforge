import logging
from pathlib import Path

from codeforge.analysis.models import (
    DependencySummary,
    DetectedTestFramework,
    SuggestedCommand,
)

logger = logging.getLogger(__name__)


def discover_test_frameworks(
    file_paths: list[str],
    test_files: list[str],
    dependency_summary: DependencySummary,
) -> list[DetectedTestFramework]:
    """
    Identifies test frameworks, maps discovered test files, and produces
    evidence-backed suggested test commands (for reference only, never executed automatically).
    """
    file_set = set(file_paths)
    dep_names = {d.name.lower() for d in dependency_summary.dependencies}
    test_frameworks: list[DetectedTestFramework] = []

    def has_file(target: str) -> bool:
        return target in file_set or any(Path(p).name == target for p in file_paths)

    # ==========================================
    # Python Test Discovery
    # ==========================================
    py_tests = [f for f in test_files if f.endswith((".py", ".pyi"))]
    if py_tests or "pytest" in dep_names or has_file("conftest.py") or has_file("pytest.ini"):
        confidence = 0.95 if ("pytest" in dep_names or has_file("conftest.py")) else 0.80
        test_frameworks.append(
            DetectedTestFramework(
                framework="pytest",
                confidence=confidence,
                test_files=py_tests,
                commands=[
                    SuggestedCommand(
                        name="run_all_pytest",
                        argv=["pytest", "-q"],
                        working_directory=".",
                        confidence=confidence,
                    ),
                    SuggestedCommand(
                        name="run_pytest_verbose",
                        argv=["pytest", "-v"],
                        working_directory=".",
                        confidence=confidence - 0.05,
                    ),
                ],
            )
        )
    elif py_tests:
        test_frameworks.append(
            DetectedTestFramework(
                framework="unittest",
                confidence=0.85,
                test_files=py_tests,
                commands=[
                    SuggestedCommand(
                        name="run_unittest_discover",
                        argv=["python", "-m", "unittest", "discover"],
                        working_directory=".",
                        confidence=0.85,
                    )
                ],
            )
        )

    # ==========================================
    # JS / TS Test Discovery
    # ==========================================
    js_ts_tests = [f for f in test_files if f.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"))]

    # Jest
    if "jest" in dep_names or has_file("jest.config.js") or has_file("jest.config.ts") or any("jest" in s for s in dependency_summary.scripts.values()):
        jest_tests = [f for f in js_ts_tests if not (".spec.cy." in f or ".cy." in f)]
        test_frameworks.append(
            DetectedTestFramework(
                framework="Jest",
                confidence=0.95,
                test_files=jest_tests,
                commands=[
                    SuggestedCommand(
                        name="npm_test",
                        argv=["npm", "test"],
                        working_directory=".",
                        confidence=0.95,
                    ),
                    SuggestedCommand(
                        name="npx_jest",
                        argv=["npx", "jest"],
                        working_directory=".",
                        confidence=0.90,
                    ),
                ],
            )
        )

    # Vitest
    if "vitest" in dep_names or has_file("vitest.config.js") or has_file("vitest.config.ts"):
        test_frameworks.append(
            DetectedTestFramework(
                framework="Vitest",
                confidence=0.95,
                test_files=js_ts_tests,
                commands=[
                    SuggestedCommand(
                        name="run_vitest",
                        argv=["npx", "vitest", "run"],
                        working_directory=".",
                        confidence=0.95,
                    )
                ],
            )
        )

    # Playwright
    if "@playwright/test" in dep_names or "playwright" in dep_names or has_file("playwright.config.js") or has_file("playwright.config.ts"):
        test_frameworks.append(
            DetectedTestFramework(
                framework="Playwright",
                confidence=0.95,
                test_files=[f for f in js_ts_tests if "e2e" in f or "playwright" in f or "spec" in f],
                commands=[
                    SuggestedCommand(
                        name="run_playwright",
                        argv=["npx", "playwright", "test"],
                        working_directory=".",
                        confidence=0.95,
                    )
                ],
            )
        )

    # Cypress
    if "cypress" in dep_names or has_file("cypress.config.js") or has_file("cypress.config.ts"):
        cy_tests = [f for f in js_ts_tests if ".cy." in f or "cypress" in f]
        test_frameworks.append(
            DetectedTestFramework(
                framework="Cypress",
                confidence=0.95,
                test_files=cy_tests,
                commands=[
                    SuggestedCommand(
                        name="run_cypress_headless",
                        argv=["npx", "cypress", "run"],
                        working_directory=".",
                        confidence=0.90,
                    )
                ],
            )
        )

    # ==========================================
    # Java Test Discovery
    # ==========================================
    java_tests = [f for f in test_files if f.endswith(".java") or f.endswith(".kt")]
    if has_file("pom.xml"):
        test_frameworks.append(
            DetectedTestFramework(
                framework="JUnit / Maven",
                confidence=0.95,
                test_files=java_tests,
                commands=[
                    SuggestedCommand(
                        name="mvn_test",
                        argv=["mvn", "test"],
                        working_directory=".",
                        confidence=0.95,
                    )
                ],
            )
        )
    elif has_file("build.gradle") or has_file("build.gradle.kts") or has_file("gradlew"):
        test_frameworks.append(
            DetectedTestFramework(
                framework="JUnit / Gradle",
                confidence=0.95,
                test_files=java_tests,
                commands=[
                    SuggestedCommand(
                        name="gradle_test",
                        argv=["./gradlew", "test"],
                        working_directory=".",
                        confidence=0.95,
                    )
                ],
            )
        )

    # ==========================================
    # Go Test Discovery
    # ==========================================
    go_tests = [f for f in test_files if f.endswith("_test.go")]
    if go_tests or has_file("go.mod"):
        test_frameworks.append(
            DetectedTestFramework(
                framework="Go test",
                confidence=0.95,
                test_files=go_tests,
                commands=[
                    SuggestedCommand(
                        name="go_test_all",
                        argv=["go", "test", "./..."],
                        working_directory=".",
                        confidence=0.95,
                    )
                ],
            )
        )

    # ==========================================
    # Rust Test Discovery
    # ==========================================
    if has_file("Cargo.toml"):
        rust_tests = [f for f in test_files if f.endswith(".rs")]
        test_frameworks.append(
            DetectedTestFramework(
                framework="Cargo test",
                confidence=0.95,
                test_files=rust_tests,
                commands=[
                    SuggestedCommand(
                        name="cargo_test_all",
                        argv=["cargo", "test"],
                        working_directory=".",
                        confidence=0.95,
                    )
                ],
            )
        )

    return sorted(test_frameworks, key=lambda t: t.framework)
