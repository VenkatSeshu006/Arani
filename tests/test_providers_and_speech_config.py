"""Unit tests for DeepSeek/Mistral/xAI/Together presets and independent speech config."""

from __future__ import annotations

from core.llm import AraniLLM
import tools.speech as speech_mod


def test_cloud_provider_presets_include_deepseek_mistral_xai_together():
    expected = {
        "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
        "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
        "xai": ("https://api.x.ai/v1", "XAI_API_KEY"),
        "together": ("https://api.together.xyz/v1", "TOGETHER_API_KEY"),
    }
    for name, (url, env_key) in expected.items():
        assert name in AraniLLM.CLOUD_PROVIDERS
        assert name in AraniLLM._CLOUD_PRIORITY
        got_url, got_key, got_model = AraniLLM.CLOUD_PROVIDERS[name]
        assert got_url == url
        assert got_key == env_key
        assert got_model


def test_detect_cloud_provider_prefers_explicit_new_preset(monkeypatch):
    for _, env_key, _ in AraniLLM.CLOUD_PROVIDERS.values():
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setenv("MISTRAL_API_KEY", "test-mistral")
    detected = AraniLLM._detect_cloud_provider("mistral")
    assert detected is not None
    assert detected[0] == "mistral"
    assert detected[2] == "MISTRAL_API_KEY"


def test_speech_status_and_pipeline_selection_are_independent(monkeypatch):
    monkeypatch.setattr(speech_mod, "_has_faster_whisper", lambda: False)
    monkeypatch.setattr(speech_mod, "_is_windows", lambda: True)

    st_off = speech_mod.speech_status({"speech": {"stt_backend": "none", "tts_backend": "windows_system_speech"}})
    assert st_off["stt_available"] is False
    assert st_off["stt_backend"] is None
    assert st_off["tts_available"] is True
    assert st_off["tts_backend"] == "windows_system_speech"

    st_missing = speech_mod.speech_status({"speech": {"stt_backend": "faster_whisper", "tts_backend": "none"}})
    assert st_missing["stt_available"] is False
    assert st_missing["tts_available"] is False

    res_stt = speech_mod.transcribe_wav_bytes(b"RIFF0000WAVE", config={"speech": {"stt_backend": "none"}})
    assert res_stt["success"] is False
    assert "stt_backend='none'" in res_stt["error"]

    res_tts = speech_mod.speak_text("hello", config={"speech": {"tts_backend": "none"}})
    assert res_tts["success"] is False
    assert "tts_backend='none'" in res_tts["error"]
