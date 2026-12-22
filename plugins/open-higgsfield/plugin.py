def register(api):
    from tools.external.higgsfield import configured, studio_status, studio_catalog, studio_submit
    api.register_tool("higgsfield_studio", studio_status, "Check local Studio installation and API readiness.", read_only=True, group="docs")
    api.register_tool("higgsfield_catalog", studio_catalog,
                      "List local Studio models, pass model for settings or model and prompt to preview the request offline.",
                      read_only=True, group="docs")
    api.health.update(studio=studio_status(), api_configured=configured())
    if not api.network_enabled:
        api.health["network"] = "disabled"
        return
    api.register_tool("higgsfield_submit", studio_submit,
                      "Submit a paid generation with a Studio model ID, prompt, settings and media. Only on explicit request.",
                      group="docs")
    from tools.external.higgsfield import higgsfield_generate, higgsfield_status

    api.register_tool(
        name="higgsfield_generate",
        description="Generate an image or video via OpenHiggsfield platform API. Arguments: model (string), prompt (string), aspect_ratio (string, optional), duration (integer, optional).",
        function=higgsfield_generate,
        group="docs",
    )
    api.register_tool(
        name="higgsfield_status",
        description="Check status/output URLs for a Higgsfield generation request_id. Arguments: request_id (string).",
        function=higgsfield_status,
        group="docs",
    )
