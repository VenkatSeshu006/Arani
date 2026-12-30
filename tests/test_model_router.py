"""
Test suite for the dual model routing system.
"""

import pytest
from core.model_router import ModelRouter, RequestType


@pytest.fixture
def config():
    """Test configuration with dual models."""
    return {
        "model": {
            "chat_model": "small-model:1",
            "task_model": "large-model:1",
            "name": "large-model:1",
            "model_switching": {
                "enabled": True,
                "auto_load_task_model": True,
                "preload_on_startup": False,
            }
        }
    }


@pytest.fixture
def config_disabled():
    """Test configuration with model switching disabled."""
    return {
        "model": {
            "chat_model": "small-model:1",
            "task_model": "large-model:1",
            "name": "large-model:1",
            "model_switching": {
                "enabled": False,
            }
        }
    }


def test_model_router_chat_uses_small_model(config):
    """Chat requests should use the small chat model."""
    router = ModelRouter(config)
    model = router.select_model(RequestType.CHAT)
    assert model == "small-model:1"


def test_model_router_question_uses_small_model(config):
    """Question requests should use the small chat model."""
    router = ModelRouter(config)
    model = router.select_model(RequestType.QUESTION)
    assert model == "small-model:1"


def test_model_router_task_signals_large_model(config):
    """Task requests should signal for the large model."""
    router = ModelRouter(config)
    model = router.select_model(RequestType.TASK)
    
    # Initially returns chat model, but marks pending switch
    assert model == "small-model:1"
    assert router.pending_model_switch == "large-model:1"


def test_model_router_confirm_task_switch(config):
    """Confirming task switch should return the large model."""
    router = ModelRouter(config)
    router.select_model(RequestType.TASK)
    
    # Confirm the switch
    model = router.confirm_task_switch()
    assert model == "large-model:1"
    assert router.current_model == "large-model:1"
    assert router.pending_model_switch is None


def test_model_router_no_switch_if_not_pending(config):
    """Confirm task switch should return None if no switch pending."""
    router = ModelRouter(config)
    model = router.confirm_task_switch()
    assert model is None


def test_model_router_disabled_uses_default(config_disabled):
    """With switching disabled, should use the default model."""
    router = ModelRouter(config_disabled)
    
    # All requests should use default model
    assert router.select_model(RequestType.CHAT) == "large-model:1"
    assert router.select_model(RequestType.QUESTION) == "large-model:1"
    assert router.select_model(RequestType.TASK) == "large-model:1"
    
    # No pending switches
    assert router.pending_model_switch is None


def test_model_router_state_tracking(config):
    """Model router should track current and pending state."""
    router = ModelRouter(config)
    
    # Initial state
    assert router.current_model == "small-model:1"
    assert router.pending_model_switch is None
    
    # After chat
    router.select_model(RequestType.CHAT)
    assert router.current_model == "small-model:1"
    
    # After task (pending switch)
    router.select_model(RequestType.TASK)
    assert router.pending_model_switch == "large-model:1"
    
    # Confirm switch
    router.confirm_task_switch()
    assert router.current_model == "large-model:1"
    assert router.pending_model_switch is None


def test_model_router_info(config):
    """Model router should provide info about current state."""
    router = ModelRouter(config)
    info = router.get_model_info()
    
    assert info["current_model"] == "small-model:1"
    assert info["chat_model"] == "small-model:1"
    assert info["task_model"] == "large-model:1"
    assert info["switching_enabled"] is True
    assert info["pending_switch"] is None


def test_model_router_sequence_chat_task_chat(config):
    """Test realistic sequence: chat → task → chat."""
    router = ModelRouter(config)
    
    # 1. Chat
    model1 = router.select_model(RequestType.CHAT)
    assert model1 == "small-model:1"
    
    # 2. Task (pending switch)
    model2 = router.select_model(RequestType.TASK)
    assert model2 == "small-model:1"
    assert router.pending_model_switch == "large-model:1"
    
    # 3. Confirm task switch
    model3 = router.confirm_task_switch()
    assert model3 == "large-model:1"
    assert router.current_model == "large-model:1"
    
    # 4. Back to chat (optional)
    model4 = router.select_model(RequestType.QUESTION)
    # Note: Implementation could keep it on task or switch back
    # This test just verifies it still responds
    assert model4 in ["small-model:1", "large-model:1"]


def test_model_router_gates_heavy_task_switch_when_required(config):
    """Generic TASK without a heavy feature stays on the warm chat model."""
    router = ModelRouter(config)
    assert router.select_model(RequestType.TASK, require_heavy_feature=True) == "small-model:1"
    assert router.pending_model_switch is None

    assert router.select_model(RequestType.TASK, feature="coding", require_heavy_feature=True) == "small-model:1"
    assert router.pending_model_switch == "large-model:1"

    config["model"]["model_switching"]["auto_load_task_model"] = False
    router_no_auto = ModelRouter(config)
    assert router_no_auto.select_model(RequestType.TASK, feature="coding", require_heavy_feature=True) == "small-model:1"
    assert router_no_auto.pending_model_switch is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
