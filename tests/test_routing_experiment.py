from core.model_router import ModelRouter, RequestType


def test_adaptive_task_keeps_workspace_and_planning_on_task_model():
    router = ModelRouter({"model": {
        "model_switching": {"enabled": True},
        "routing": {"adaptive_enabled": True},
        "chat_model": "chat", "task_model": "coder", "roles": {"router": "tiny"},
    }})
    assert router.resolve_role_model(role="router") == "tiny"
    assert router.resolve_role_model(request_type=RequestType.QUESTION) == "chat"
    for task in ("Rewrite notes.md", "Plan the release", "Translate my report"):
        router.select_model(RequestType.TASK, task)
        assert router.confirm_task_switch() == "coder"
    router.select_model(RequestType.TASK, "Build an app")
    assert router.select_model(RequestType.TASK, "Rephrase this sentence") == "chat"
    assert router.confirm_task_switch() is None


def test_cloud_toggle_cannot_reuse_enabled_client(monkeypatch):
    router = ModelRouter()
    monkeypatch.setenv("ARANI_CLOUD_SESSION", "on")
    enabled = router.get_client(request_type=RequestType.TASK, llm_cls=dict)
    monkeypatch.setenv("ARANI_CLOUD_SESSION", "off")
    assert router.get_client(request_type=RequestType.TASK, llm_cls=dict) is not enabled
