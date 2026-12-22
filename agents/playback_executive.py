"""Define the requested outcome before dispatching a streaming task."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PlaybackPlan:
    browser: str
    fullscreen: bool
    series: str
    episode: int | None
    season: int | None

    @classmethod
    def parse(cls, text, browser, fullscreen):
        query = re.sub(r"https://\S+", "", text, flags=re.I)
        query = re.sub(r"\b(?:(?:on|in|using|from|via) )?crunchyroll\b", "", query, flags=re.I)
        query = re.sub(r"^(?:(?:please|can you|could you|would you|open|and|watch|play|stream)\s+)+",
                       "", query.strip()+" ", flags=re.I)
        ep, sn = numbers(query)
        series = re.sub(SEASON, " ", query, flags=re.I)
        series = re.sub(EPISODE, " ", series, flags=re.I)
        series = re.sub(r"\b(?:of|from|for|me)\b", " ", series, flags=re.I)
        return cls(browser, fullscreen,
                   " ".join(series.split()).strip(" .,!?"), ep, sn)

    @property
    def required(self):
        checks = ["browser", "watch_page", "playing", "progress"]
        if self.series:
            checks.append("series")
        if self.episode is not None:
            checks.append("episode")
        if self.season is not None:
            checks.append("season")
        if self.fullscreen:
            checks.append("fullscreen")
        return checks


EPISODE = r"(?:\b(?:episode|ep\.?)\s*#?|\be|(?<=\d)e)(\d+)\b"
SEASON = r"\b(?:season\s*|s)(\d+)(?:\b|(?=e\d))"


def numbers(text):
    return tuple(int(m[1]) if (m := re.search(p, text, re.I)) else None for p in (EPISODE, SEASON))


def verify(plan, observation):
    """Re-evaluate raw observations independently of the opener's success flag."""
    title = observation.get("title") or ""
    ep, sn = numbers(title)
    import math
    positions = observation.get("positions")
    progressing = (isinstance(positions, (list, tuple)) and len(positions) >= 2
                   and all(type(p) in (int, float) and 0 <= p < math.inf for p in positions)
                   and all(a <= b for a, b in zip(positions, positions[1:]))
                   and positions[-1] > positions[0])
    checks = {
        "browser": observation.get("browser") == plan.browser,
        "watch_page": observation.get("watch_page") is True,
        "series": bool(plan.series and re.search(r"(?<!\w)" + re.escape(plan.series) + r"(?!\w)", title, re.I)),
        "episode": ep == plan.episode,
        "season": sn == plan.season,
        "playing": observation.get("playing") is True,
        "progress": progressing,
        "fullscreen": observation.get("fullscreen") is True,
    }
    return {key: checks[key] for key in plan.required}
