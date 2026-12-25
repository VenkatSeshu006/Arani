from tools.arani_tools import build_registry


def test_registered_tool_names(tmp_path):
    registry = build_registry(str(tmp_path))

    names = [tool["name"] for tool in registry.list_tools()]

    assert "list_files" in names
    assert registry.execute("preview_work_capacity", {"tasks": [], "windows": []})["available_minutes"] == 0
    assert not registry.execute("find_workspace_files", {"query": "budget spreadsheet"})["matches"]
    assert "read_file" in names
    assert "write_file" in names
    assert "create_directory" in names
    assert "run_pytest" in names
    assert "manage_memory" in names
    assert "preview_arani_source_change" in names
    assert "validate_arani_source_candidate" in names
    assert "safe_write_arani_source" in names
    assert "run_arani_pytest" in names


def test_memory_tools_are_disabled_with_memory_configuration(tmp_path):
    registry = build_registry(
        str(tmp_path), config={"memory": {"enabled": False}}
    )

    names = {tool["name"] for tool in registry.list_tools()}
    assert "manage_memory" not in names


def test_registered_write_and_read(tmp_path):
    registry = build_registry(str(tmp_path))

    registry.execute(
        "write_file",
        {
            "relative_path": "demo/hello.txt",
            "content": "Hello from Arani!",
        },
    )

    result = registry.execute(
        "read_file",
        {"relative_path": "demo/hello.txt"},
    )

    assert result == "Hello from Arani!"


def test_registered_list_files(tmp_path):
    registry = build_registry(str(tmp_path))

    registry.execute(
        "write_file",
        {"relative_path": "app.py", "content": "print('Hi')"},
    )

    result = registry.execute("list_files", {"relative_path": "."})

    assert "[FILE] app.py" in result


def test_registered_directory_creation(tmp_path):
    registry = build_registry(str(tmp_path))

    registry.execute(
        "create_directory",
        {"relative_path": "new_project"},
    )

    result = registry.execute(
        "list_files",
        {"relative_path": "."},
    )

    assert "[DIR] new_project" in result


def test_pytest_runner_respects_config_disabled(tmp_path):
    registry = build_registry(
        str(tmp_path),
        config={"execution": {"pytest_enabled": False, "python_enabled": True}},
    )
    result = registry.execute("run_pytest", {})
    assert "disabled" in result.lower()


def test_pytest_runner_respects_python_execution_disabled(tmp_path):
    registry = build_registry(
        str(tmp_path),
        config={"execution": {"pytest_enabled": True, "python_enabled": False}},
    )
    result = registry.execute("run_pytest", {})
    assert "disabled" in result.lower()


def test_arani_pytest_runner_respects_config_disabled(tmp_path):
    registry = build_registry(
        str(tmp_path),
        config={"execution": {"pytest_enabled": False, "python_enabled": True}},
    )
    result = registry.execute("run_arani_pytest", {})
    assert "disabled" in result.lower()

# ARANI_NETWORK_POLICY_TESTS
NETWORK_TOOL_NAMES = {
    "inspect_url_safety",
    "web_search",
    "fetch_webpage",
    "extract_web_content",
    "research_topic",
    "render_webpage",
    "research_topic_ai",
}


def test_network_tools_disabled_by_default(tmp_path):
    registry = build_registry(str(tmp_path))
    names = {tool["name"] for tool in registry.list_tools()}

    assert NETWORK_TOOL_NAMES.isdisjoint(names)


def test_network_tools_disabled_when_web_research_disabled(tmp_path):
    registry = build_registry(
        str(tmp_path),
        config={
            "security": {
                "allow_network": True,
                "web_research_enabled": False,
            }
        },
    )
    names = {tool["name"] for tool in registry.list_tools()}

    assert NETWORK_TOOL_NAMES.isdisjoint(names)


def test_network_tools_require_both_flags_enabled(tmp_path):
    registry = build_registry(
        str(tmp_path),
        config={
            "security": {
                "allow_network": True,
                "web_research_enabled": True,
            }
        },
    )
    names = {tool["name"] for tool in registry.list_tools()}

    assert NETWORK_TOOL_NAMES.issubset(names)
