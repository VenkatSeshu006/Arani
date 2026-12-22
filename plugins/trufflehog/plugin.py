def register(api):
    from tools.external.trufflehog import TruffleHogTools
    th_tools = TruffleHogTools(api.filesystem)
    api.register_tool(
        name="trufflehog_scan",
        description="Scan a workspace file or directory for leaked credentials (returns redacted findings). Arguments: relative_path (string, optional), verify (boolean, optional).",
        function=th_tools.trufflehog_scan,
        group="security",
    )
    api.health["installed"] = bool(TruffleHogTools._find_trufflehog())
