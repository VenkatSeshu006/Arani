from rich.console import Console

from arani import _stream_chat_response


class RecordingLive:
    instances = []

    def __init__(self, renderable, **kwargs):
        self.initial_renderable = renderable
        self.updates = []
        self.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def update(self, renderable):
        self.updates.append(renderable)


def test_streaming_panel_waits_for_content_and_shows_empty_response_notice(monkeypatch):
    import rich.live

    RecordingLive.instances.clear()
    monkeypatch.setattr(rich.live, "Live", RecordingLive)

    class EmptyModel:
        def chat(self, **kwargs):
            kwargs["stream_callback"]("")
            assert RecordingLive.instances[-1].updates == []
            kwargs["stream_callback"]("  ")
            assert RecordingLive.instances[-1].updates == []
            return ""

    response = _stream_chat_response(
        EmptyModel(),
        [],
        "system prompt",
        0.1,
        100,
        "Arani Answer",
        "blue",
        Console(),
    )

    live = RecordingLive.instances[-1]
    assert live.initial_renderable is None
    assert response == "No response content was received from the model."
    assert live.updates[-1].renderable == response


def test_streaming_panel_updates_when_first_nonempty_token_arrives(monkeypatch):
    import rich.live

    RecordingLive.instances.clear()
    monkeypatch.setattr(rich.live, "Live", RecordingLive)

    class StreamingModel:
        def chat(self, **kwargs):
            kwargs["stream_callback"]("Answer")
            return "Answer"

    response = _stream_chat_response(
        StreamingModel(),
        [],
        "system prompt",
        0.1,
        100,
        "Arani",
        "green",
        Console(),
    )

    live = RecordingLive.instances[-1]
    assert live.initial_renderable is None
    assert live.updates[0].renderable == "Answer"
    assert response == "Answer"
