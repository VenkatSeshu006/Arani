from core.context_compression import rule_based_precompress, session_consolidation, tiered_summaries
from core.loop_detector import LoopDetector


def test_precompress_and_tiered_summaries():
    msgs = [
        {"role": "user", "content": "msg 1"},
        {"role": "assistant", "content": "reply 1"},
        {"role": "tool", "content": "x" * 3000},
        {"role": "user", "content": "msg 2"},
        {"role": "assistant", "content": "reply 2"},
        {"role": "user", "content": "latest"},
    ]
    pre = rule_based_precompress(msgs, max_tool_chars=500)
    assert "[...truncated]" in pre[2]["content"]
    assert len(pre[2]["content"]) < 600

    cons = session_consolidation(msgs, threshold=0.5)
    assert cons[0]["role"] == "system"
    assert len(cons) == 4

    tiered = tiered_summaries(msgs, threshold=0.6)
    assert tiered[0]["role"] == "system"
    assert tiered[-1]["content"] == "latest"


def test_loop_detector_ping_pong_warn_before_block():
    det = LoopDetector()
    det.record("read_file", {"p": "a"})
    det.record("edit_file", {"p": "a"})
    det.record("read_file", {"p": "a"})
    det.record("edit_file", {"p": "a"})
    first = det.check_cycle(warn_before_block=True)
    assert first["warned"] is True and first["blocked"] is False
    second = det.check_cycle(warn_before_block=True)
    assert second["blocked"] is True
