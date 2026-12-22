def main() -> None:
    import importlib.util
    from pathlib import Path
    import sys

    package = Path(__file__).resolve().parent
    root = package / "_app"
    if not (root / "arani.py").is_file():
        root = package.parents[1]
    if not (root / "arani.py").is_file():
        raise RuntimeError("Incomplete Arani installation. Install the wheel built by tools/package_release.py --wheel.")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location("_arani_cli", root / "arani.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main()
