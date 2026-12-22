from tools.arani_tools import build_registry


def test_development_plan_has_phases_criteria_and_risks(tmp_path):
    registry = build_registry(str(tmp_path))
    plan = registry.execute("create_development_plan", {
        "task": "Fix authentication bug in auth.py",
        "project_path": "demo",
    })

    assert plan["goal"] == "Fix authentication bug in auth.py"
    assert "auth.py" in plan["identified_files"]
    assert len(plan["steps"]) >= 4
    assert plan["acceptance_criteria"]
    assert plan["risks"]


def test_inspect_file_returns_metadata_and_content(tmp_path):
    registry = build_registry(str(tmp_path))
    registry.execute("write_file", {
        "relative_path": "src/example.py",
        "content": "print('arani')\n",
    })

    result = registry.execute("inspect_file", {"relative_path": "src/example.py"})

    assert result["line_count"] == 1
    assert result["extension"] == ".py"
    assert result["content"] == "print('arani')\n"


def test_preview_change_does_not_modify_file(tmp_path):
    registry = build_registry(str(tmp_path))
    registry.execute("write_file", {
        "relative_path": "sample.py",
        "content": "old = True\n",
    })

    result = registry.execute("preview_file_change", {
        "relative_path": "sample.py",
        "proposed_content": "new = True\n",
    })

    assert result["changed"] is True
    assert "-old = True" in result["diff"]
    assert "+new = True" in result["diff"]
    assert registry.execute("read_file", {"relative_path": "sample.py"}) == "old = True\n"


def test_safe_write_creates_file_and_verifies(tmp_path):
    registry = build_registry(str(tmp_path))
    result = registry.execute("safe_write_file", {
        "relative_path": "new.py",
        "content": "value = 1\n",
    })

    assert result["verified"] is True
    assert result["created_new_file"] is True
    assert registry.execute("read_file", {"relative_path": "new.py"}) == "value = 1\n"


def test_safe_write_backs_up_existing_file(tmp_path):
    registry = build_registry(str(tmp_path))
    registry.execute("write_file", {
        "relative_path": "existing.py",
        "content": "before = True\n",
    })

    result = registry.execute("safe_write_file", {
        "relative_path": "existing.py",
        "content": "after = True\n",
    })

    assert result["verified"] is True
    assert result["backup"] is not None
    assert registry.execute("read_file", {"relative_path": "existing.py"}) == "after = True\n"
    assert registry.execute("read_file", {"relative_path": result["backup"]}) == "before = True\n"


def test_safe_write_rejects_workspace_escape(tmp_path):
    registry = build_registry(str(tmp_path))
    try:
        registry.execute("safe_write_file", {
            "relative_path": "../escape.txt",
            "content": "nope",
        })
    except Exception as exc:
        assert "outside Arani" in str(exc)
    else:
        raise AssertionError("Expected workspace escape rejection")


def test_preview_new_file(tmp_path):
    registry = build_registry(str(tmp_path))
    result = registry.execute("preview_file_change", {
        "relative_path": "new.txt",
        "proposed_content": "hello\n",
    })

    assert result["existing_file"] is False
    assert result["changed"] is True
    assert registry.execute("list_files", {"relative_path": "."}) == []
