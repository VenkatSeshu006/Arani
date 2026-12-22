def register(api):
    if not api.network_enabled:
        api.health["network"] = "disabled"
        return
    from tools.external.scout import ScoutTools
    scout_tools = ScoutTools()
    api.register_tool(
        name="scout_scrape_profile",
        description="Scrape a public social profile via Scout (instagram, tiktok, linkedin, github, youtube, twitch, linktree, pinterest). Arguments: platform (string), username (string).",
        function=scout_tools.scout_scrape_profile,
        group="research",
    )
    api.health["installed"] = bool(scout_tools._python_exe())
