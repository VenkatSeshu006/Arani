from skills.loader import SkillLoader
from skills.selector import SkillSelector


def test_ponytail_is_discovered_and_selected_for_coding_work():
    skill = SkillLoader().load("ponytail")

    selected = SkillSelector().select(
        "Implement a small Python feature and tests using the simplest complete solution."
    )

    assert skill.name == "ponytail"
    assert "smallest complete solution" in skill.instructions
    assert any(item.name == "ponytail" for item in selected)