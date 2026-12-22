def register(api):
    from tools.external.astryx import AstryxTools
    astryx_tools = AstryxTools(api.filesystem)
    api.register_tool(
        name="astryx_cli",
        description="Run Astryx design-system CLI commands (search, component, hook, docs, template, build, theme, tokens, manifest, init, doctor, swizzle). Arguments: command (string), args (list of strings, optional), relative_path (string, optional), json_output (boolean, optional).",
        function=astryx_tools.astryx_cli,
        group="dev",
    )
    api.health["installed"] = bool(AstryxTools._find_astryx())
