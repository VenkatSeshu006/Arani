def register(api):
    from tools.external.bla import BLATools
    bla_tools = BLATools(api.filesystem)
    api.register_tool(
        name="bla_audit",
        description="Run a read-only BLA pre-flight REA exposure audit on a workspace file or directory. Arguments: relative_path (string, optional).",
        function=bla_tools.bla_audit,
        group="security",
    )
    api.register_tool(
        name="bla_inspect_release",
        description="Run a read-only BLA source-map and symbol exposure check on a workspace build artifact. Arguments: relative_path (string, optional).",
        function=bla_tools.bla_inspect_release,
        group="security",
    )
    api.health["installed"] = bool(BLATools._find_bla())
