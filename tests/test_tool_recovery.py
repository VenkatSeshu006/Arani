from core.tool_recovery import normalize_tool_action, normalize_tool_arguments, normalize_workspace_path


def test_strip_workspace_projects_prefix():
    assert normalize_workspace_path("workspace/projects/arani_7f_acceptance/calculator.py", "C:/AI-Lab/Arani/workspace/projects") == "arani_7f_acceptance/calculator.py"


def test_strip_projects_prefix_when_workspace_is_projects_root():
    assert normalize_workspace_path("projects/arani_7f_acceptance", "C:/AI-Lab/Arani/workspace/projects") == "arani_7f_acceptance"


def test_absolute_path_inside_workspace_becomes_relative():
    assert normalize_workspace_path("C:/AI-Lab/Arani/workspace/projects/arani_7f_acceptance/tests", "C:/AI-Lab/Arani/workspace/projects") == "arani_7f_acceptance/tests"


def test_parent_traversal_is_not_hidden():
    assert normalize_workspace_path("../outside/file.py", "C:/AI-Lab/Arani/workspace/projects") == "../outside/file.py"


def test_create_file_alias_maps_to_safe_write_file():
    action, args = normalize_tool_action("create_file", {"path": "workspace/projects/demo/a.py", "text": "print(1)"})
    assert action == "safe_write_file"
    assert args == {"relative_path": "workspace/projects/demo/a.py", "content": "print(1)"}


def test_normalize_tool_arguments_paths_and_test_files():
    args = normalize_tool_arguments({
        "relative_path": "workspace/projects/demo",
        "project_path": "projects/demo",
        "test_path": "workspace/projects/demo/tests",
        "test_files": ["workspace/projects/demo/test_a.py"],
    }, "C:/AI-Lab/Arani/workspace/projects")
    assert args == {
        "relative_path": "demo",
        "project_path": "demo",
        "test_path": "demo/tests",
        "test_files": ["demo/test_a.py"],
    }
