import json
import logging
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

from codeforge.analysis.models import (
    DeclaredDependency,
    DependencySummary,
    DetectedManifest,
)

logger = logging.getLogger(__name__)


def normalize_dep_name(raw_name: str) -> tuple[str, str | None]:
    """Splits a raw dependency string (e.g. 'pytest>=8.0; python_version > 3.8') into name and specifier."""
    clean = raw_name.split(";")[0].strip()
    match = re.search(r"([><=~!].*)", clean)
    if match:
        name = clean[: match.start()].strip()
        spec = match.group(1).strip()
        return name, spec
    return clean, None


def parse_pyproject_toml(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
        project_tbl = data.get("project", {})
        proj_name = project_tbl.get("name")
        manifests.append(DetectedManifest(path=rel_path, ecosystem="Python", project_name=proj_name))

        # Runtime constraints
        if "requires-python" in project_tbl:
            summary.runtime_constraints["python"] = str(project_tbl["requires-python"])

        # Dependencies
        for dep in project_tbl.get("dependencies", []):
            if isinstance(dep, str):
                name, spec = normalize_dep_name(dep)
                if name:
                    summary.dependencies.append(
                        DeclaredDependency(name=name, specifier=spec, is_dev=False, source_manifest=rel_path)
                    )

        # Optional / dev dependencies
        for group, deps in project_tbl.get("optional-dependencies", {}).items():
            is_dev = group.lower() in {"dev", "test", "testing", "doc", "docs"}
            if isinstance(deps, list):
                for dep in deps:
                    if isinstance(dep, str):
                        name, spec = normalize_dep_name(dep)
                        if name:
                            summary.dependencies.append(
                                DeclaredDependency(name=name, specifier=spec, is_dev=is_dev, source_manifest=rel_path)
                            )

        # Scripts
        for script_name, cmd in project_tbl.get("scripts", {}).items():
            summary.scripts[script_name] = str(cmd)

        # Tool poetry support
        poetry_tbl = data.get("tool", {}).get("poetry", {})
        if poetry_tbl:
            if not proj_name and "name" in poetry_tbl:
                manifests[-1].project_name = poetry_tbl["name"]
            for name, spec in poetry_tbl.get("dependencies", {}).items():
                if name.lower() == "python":
                    summary.runtime_constraints["python"] = str(spec)
                else:
                    summary.dependencies.append(
                        DeclaredDependency(name=name, specifier=str(spec), is_dev=False, source_manifest=rel_path)
                    )
            # Dev dependencies
            for name, spec in poetry_tbl.get("dev-dependencies", {}).items():
                summary.dependencies.append(
                    DeclaredDependency(name=name, specifier=str(spec), is_dev=True, source_manifest=rel_path)
                )

    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def parse_requirements_txt(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        manifests.append(DetectedManifest(path=rel_path, ecosystem="Python"))
        is_dev = "dev" in rel_path.lower() or "test" in rel_path.lower()
        content = path.read_text(encoding="utf-8", errors="replace")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("-r") or line.startswith("-e"):
                continue
            dep_name = re.split(r"[><=~;!]", line)[0].strip()
            if dep_name:
                summary.dependencies.append(
                    DeclaredDependency(name=dep_name, specifier=line, is_dev=is_dev, source_manifest=rel_path)
                )
    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def parse_package_json(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        proj_name = data.get("name")
        manifests.append(DetectedManifest(path=rel_path, ecosystem="Node/JavaScript", project_name=proj_name))

        # Scripts
        for s_name, cmd in data.get("scripts", {}).items():
            summary.scripts[s_name] = str(cmd)

        # Dependencies
        for d_name, spec in data.get("dependencies", {}).items():
            summary.dependencies.append(
                DeclaredDependency(name=d_name, specifier=str(spec), is_dev=False, source_manifest=rel_path)
            )

        # Dev dependencies
        for d_name, spec in data.get("devDependencies", {}).items():
            summary.dependencies.append(
                DeclaredDependency(name=d_name, specifier=str(spec), is_dev=True, source_manifest=rel_path)
            )

        # Peer dependencies
        for d_name, spec in data.get("peerDependencies", {}).items():
            summary.dependencies.append(
                DeclaredDependency(name=d_name, specifier=str(spec), is_dev=False, source_manifest=rel_path)
            )

        # Engines
        for eng, ver in data.get("engines", {}).items():
            summary.runtime_constraints[eng] = str(ver)

    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def parse_pom_xml(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        root = ET.fromstring(content)
        # Strip XML namespaces
        ns_pattern = re.compile(r"\{.*\}")
        for elem in root.iter():
            elem.tag = ns_pattern.sub("", elem.tag)

        art_id = root.findtext("artifactId")
        manifests.append(DetectedManifest(path=rel_path, ecosystem="Java/Maven", project_name=art_id))

        deps_elem = root.find("dependencies")
        if deps_elem is not None:
            for dep in deps_elem.findall("dependency"):
                g_id = dep.findtext("groupId") or ""
                a_id = dep.findtext("artifactId") or ""
                version = dep.findtext("version") or None
                scope = dep.findtext("scope") or "compile"
                full_name = f"{g_id}:{a_id}" if g_id else a_id
                if full_name:
                    summary.dependencies.append(
                        DeclaredDependency(
                            name=full_name,
                            specifier=version,
                            is_dev=(scope.lower() == "test"),
                            source_manifest=rel_path,
                        )
                    )
    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def parse_build_gradle(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        manifests.append(DetectedManifest(path=rel_path, ecosystem="Java/Gradle"))
        content = path.read_text(encoding="utf-8", errors="replace")
        # Match standard dependency patterns: implementation '...', testImplementation "..."
        dep_pattern = re.compile(r"(implementation|api|testImplementation|testCompile|compile)\s+['\"]([^'\"]+)['\"]")
        for match in dep_pattern.finditer(content):
            scope = match.group(1).lower()
            dep_coord = match.group(2)
            is_dev = "test" in scope
            summary.dependencies.append(
                DeclaredDependency(name=dep_coord, is_dev=is_dev, source_manifest=rel_path)
            )
    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def parse_cargo_toml(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
        proj_name = data.get("package", {}).get("name")
        manifests.append(DetectedManifest(path=rel_path, ecosystem="Rust/Cargo", project_name=proj_name))

        for name, spec in data.get("dependencies", {}).items():
            spec_str = spec if isinstance(spec, str) else json.dumps(spec)
            summary.dependencies.append(
                DeclaredDependency(name=name, specifier=str(spec_str), is_dev=False, source_manifest=rel_path)
            )

        for name, spec in data.get("dev-dependencies", {}).items():
            spec_str = spec if isinstance(spec, str) else json.dumps(spec)
            summary.dependencies.append(
                DeclaredDependency(name=name, specifier=str(spec_str), is_dev=True, source_manifest=rel_path)
            )
    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def parse_go_mod(
    path: Path, rel_path: str, summary: DependencySummary, manifests: list[DetectedManifest], warnings: list[str]
) -> None:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        lines = content.splitlines()
        mod_name = None
        in_require_block = False

        for line in lines:
            line = line.strip()
            if not line or line.startswith("//"):
                continue

            if line.startswith("module "):
                mod_name = line.split("module ", 1)[1].strip()
            elif line.startswith("go "):
                summary.runtime_constraints["go"] = line.split("go ", 1)[1].strip()
            elif line.startswith("require ("):
                in_require_block = True
            elif in_require_block and line == ")":
                in_require_block = False
            elif in_require_block:
                parts = line.split()
                if len(parts) >= 2:
                    summary.dependencies.append(
                        DeclaredDependency(name=parts[0], specifier=parts[1], is_dev=False, source_manifest=rel_path)
                    )
            elif line.startswith("require "):
                parts = line.split()
                if len(parts) >= 3:
                    summary.dependencies.append(
                        DeclaredDependency(name=parts[1], specifier=parts[2], is_dev=False, source_manifest=rel_path)
                    )

        manifests.append(DetectedManifest(path=rel_path, ecosystem="Go", project_name=mod_name))
    except Exception as exc:
        warnings.append(f"Failed to parse {rel_path}: {exc}")


def analyze_manifests(
    repo_root: Path, file_paths: list[str]
) -> tuple[DependencySummary, list[DetectedManifest], list[str]]:
    """Analyzes all discovered manifests across the repository and builds a unified DependencySummary."""
    summary = DependencySummary()
    manifests: list[DetectedManifest] = []
    warnings: list[str] = []

    for rel_path in file_paths:
        fname = Path(rel_path).name
        full_path = repo_root / rel_path

        if not full_path.exists():
            continue

        if fname == "pyproject.toml":
            summary.manifests.append(rel_path)
            parse_pyproject_toml(full_path, rel_path, summary, manifests, warnings)
        elif fname in {"requirements.txt", "requirements-dev.txt", "dev-requirements.txt"} or fname.endswith("-requirements.txt"):
            summary.manifests.append(rel_path)
            parse_requirements_txt(full_path, rel_path, summary, manifests, warnings)
        elif fname == "package.json":
            summary.manifests.append(rel_path)
            parse_package_json(full_path, rel_path, summary, manifests, warnings)
        elif fname == "pom.xml":
            summary.manifests.append(rel_path)
            parse_pom_xml(full_path, rel_path, summary, manifests, warnings)
        elif fname in {"build.gradle", "build.gradle.kts"}:
            summary.manifests.append(rel_path)
            parse_build_gradle(full_path, rel_path, summary, manifests, warnings)
        elif fname == "Cargo.toml":
            summary.manifests.append(rel_path)
            parse_cargo_toml(full_path, rel_path, summary, manifests, warnings)
        elif fname == "go.mod":
            summary.manifests.append(rel_path)
            parse_go_mod(full_path, rel_path, summary, manifests, warnings)

    return summary, manifests, warnings
