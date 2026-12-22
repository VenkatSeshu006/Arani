
"""Tests for Arani project discovery."""

from tools.project_discovery import ProjectDiscovery


def create_project(root, name, marker="pyproject.toml"):
    project = root / name
    project.mkdir(parents=True, exist_ok=True)
    (project / marker).write_text("test project", encoding="utf-8")
    return project


def test_discover_python_project(tmp_path):
    create_project(tmp_path, "myapp", "pyproject.toml")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == ["myapp"]


def test_discover_nested_project(tmp_path):
    create_project(tmp_path, "group/nestedapp", "go.mod")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == ["group/nestedapp"]


def test_resolve_single_project_without_mention_returns_none(tmp_path):
    create_project(tmp_path, "myapp", "pyproject.toml")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Reply with exactly: ready") is None


def test_resolve_explicit_single_project_name(tmp_path):
    create_project(tmp_path, "myapp", "pyproject.toml")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Fix the bugs in myapp") == "myapp"


def test_resolve_explicit_project_name(tmp_path):
    create_project(tmp_path, "alpha", "package.json")
    create_project(tmp_path, "beta", "pom.xml")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Update alpha and fix the bugs") == "alpha"


def test_resolve_explicit_nested_project_path(tmp_path):
    create_project(tmp_path, "group/alpha", "go.mod")
    create_project(tmp_path, "group/beta", "package.json")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Fix group/alpha") == "group/alpha"


def test_resolve_unique_project_from_mentioned_child_module(tmp_path):
    project = create_project(tmp_path, "arani-project")
    (project / "calculator.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Add multiplication to the calculator project") == "arani-project"


def test_mentioned_child_module_does_not_choose_between_projects(tmp_path):
    alpha = create_project(tmp_path, "alpha", "package.json")
    beta = create_project(tmp_path, "beta", "pyproject.toml")
    (alpha / "calculator.py").write_text("", encoding="utf-8")
    (beta / "calculator.py").write_text("", encoding="utf-8")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Update the calculator project") is None


def test_ambiguous_projects_return_none(tmp_path):
    create_project(tmp_path, "alpha", "package.json")
    create_project(tmp_path, "beta", "pom.xml")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Fix the application") is None


def test_no_projects_returns_none(tmp_path):
    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == []
    assert discovery.resolve("General task") is None


def test_requirements_only_is_not_project(tmp_path):
    create_project(tmp_path, "task_folder", "requirements.txt")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == []


def test_makefile_only_is_not_project(tmp_path):
    create_project(tmp_path, "task_folder", "Makefile")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == []


def test_ignored_directories_are_not_scanned(tmp_path):
    ignored_project = tmp_path / "node_modules" / "fake_project"
    ignored_project.mkdir(parents=True)
    (ignored_project / "package.json").write_text(
        "{}",
        encoding="utf-8",
    )

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == []


def test_workspace_escape_is_rejected(tmp_path):
    discovery = ProjectDiscovery(tmp_path)

    assert discovery._safe_resolve("../outside") is None


def test_safe_path_inside_workspace(tmp_path):
    project = tmp_path / "myapp"
    project.mkdir()

    discovery = ProjectDiscovery(tmp_path)

    result = discovery._safe_resolve("myapp")

    assert result == project.resolve()


def test_duplicate_basenames_are_ambiguous(tmp_path):
    create_project(tmp_path, "group1/app", "package.json")
    create_project(tmp_path, "group2/app", "pyproject.toml")

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.resolve("Fix app") is None


def test_workspace_root_is_not_project(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "workspace root",
        encoding="utf-8",
    )

    discovery = ProjectDiscovery(tmp_path)

    assert discovery.discover() == []
