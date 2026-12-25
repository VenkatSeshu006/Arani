from core.task_delegator import PROACTIVE_ROLES, suggest_subagent


def test_proactive_subagent_delegation():
    assert set(PROACTIVE_ROLES) == {"scout", "builder", "writer", "reviewer", "tidier"}
    assert suggest_subagent("review my draft report", mode="ask") is None
    assert suggest_subagent("review my draft report", mode="auto")["role"] == "reviewer"
    assert suggest_subagent("tidy up my downloads folder", mode="auto")["role"] == "tidier"
    assert suggest_subagent("draft a proposal for Acme", mode="auto")["role"] == "writer"
    assert suggest_subagent("research latest laptops online", mode="auto")["role"] == "scout"
    assert suggest_subagent("fix the failing pytest test", mode="auto")["role"] == "builder"
    assert suggest_subagent("click the button on my screen", mode="auto") is None
    assert suggest_subagent("thanks!", mode="auto") is None
