from tools.arani_tools import build_registry


def test_codebase_scanner_detects_python_project(tmp_path):
    registry = build_registry(str(tmp_path))
    registry.execute("write_file", {
        "relative_path": "main.py",
        "content": "from fastapi import FastAPI\napp = FastAPI()",
    })
    registry.execute("write_file", {
        "relative_path": "requirements.txt",
        "content": "fastapi\npytest",
    })

    report = registry.execute("analyze_codebase", {"relative_path": "."})

    assert report["file_count"] == 2
    assert "Python" in report["languages"]
    assert "FastAPI" in report["frameworks"]
    assert "main.py" in report["entry_points"]
    assert "requirements.txt" in report["dependency_manifests"]


def test_codebase_scanner_ignores_generated_directories(tmp_path):
    registry = build_registry(str(tmp_path))
    registry.execute("write_file", {
        "relative_path": "src/app.py",
        "content": "print('hello')",
    })
    registry.execute("write_file", {
        "relative_path": "node_modules/pkg/index.js",
        "content": "ignored",
    })
    registry.execute("write_file", {
        "relative_path": ".venv/lib/ignored.py",
        "content": "ignored",
    })

    report = registry.execute("analyze_codebase", {"relative_path": "."})

    assert "src/app.py" in report["tree"]
    assert not any("node_modules" in item for item in report["tree"])
    assert not any(".venv" in item for item in report["tree"])


def test_codebase_scanner_rejects_path_escape(tmp_path):
    registry = build_registry(str(tmp_path))

    try:
        registry.execute("analyze_codebase", {"relative_path": "../"})
    except Exception as exc:
        assert "outside Arani" in str(exc)
    else:
        raise AssertionError("Expected workspace containment error")


def test_codebase_scanner_rejects_file_target(tmp_path):
    registry = build_registry(str(tmp_path))
    registry.execute("write_file", {
        "relative_path": "not_a_directory.txt",
        "content": "text",
    })

    try:
        registry.execute("analyze_codebase", {"relative_path": "not_a_directory.txt"})
    except NotADirectoryError:
        pass
    else:
        raise AssertionError("Expected NotADirectoryError")
