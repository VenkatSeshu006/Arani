import sqlite3
from contextlib import closing

from skills.manager import SkillManager


def test_repeated_use_keeps_skill_source_unchanged(tmp_path):
    folder = tmp_path / "library" / "demo"
    folder.mkdir(parents=True)
    guide = folder / "SKILL.md"
    source = b"---\nname: demo\n---\nInstructions"
    guide.write_bytes(source)
    for _ in range(2):
        SkillManager(folder.parent).record_usage("demo")
    assert guide.read_bytes() == source
    with closing(sqlite3.connect(tmp_path / ".usage.sqlite3")) as db:
        assert db.execute("SELECT name, uses FROM usage").fetchall() == [("demo", 2)]
