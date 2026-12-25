import struct

from tools.audio_vad import EnergyVAD, SpeechFragments, clean_transcript, heard_speech, is_stop


def _tone(amp: int, n_samples: int = 480) -> bytes:
    return struct.pack("<" + "h" * n_samples, *([amp] * n_samples))


def test_vad_silence_clean_and_stop_words():
    silent = _tone(0, 1600)
    loud = _tone(4000, 1600)
    assert heard_speech(silent, 16000) is False
    assert heard_speech(loud, 16000) is True

    vad = EnergyVAD(rate=16000, start_ms=90, hangover_ms=200)
    assert vad.feed(silent) == []
    events = vad.feed(loud)
    assert any(e.kind == "start" for e in events)
    end_events = vad.feed(silent) + vad.feed(silent) + vad.feed(silent)
    assert any(e.kind == "end" for e in end_events)

    assert clean_transcript("[BLANK_AUDIO] hello ♪ (coughing) world") == "hello world"
    assert clean_transcript("[BLANK_AUDIO] ♪") == ""

    assert is_stop("stop") is True
    assert is_stop("Hey Arani, stop!") is True
    assert is_stop("रुको") is True
    assert is_stop("stop the timer") is False


def test_speech_fragments_stitch():
    now = [0.0]
    frag = SpeechFragments(timeout_s=5.0, clock=lambda: now[0])
    assert frag("open Chrome and") == ""
    now[0] = 2.0
    assert frag("search for weather") == "open Chrome and search for weather"
    assert frag("stop") == "stop"
