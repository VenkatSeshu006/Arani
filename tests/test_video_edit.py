import re
import pytest

from tools.filesystem import AraniFilesystem, WorkspaceViolationError
from tools.video_edit import VideoEditor, _run, _input


def test_video_edit_boundaries(tmp_path):
    editor = VideoEditor(AraniFilesystem(tmp_path))
    video = tmp_path / "source.mp4"
    video.write_bytes(b"invalid")
    with pytest.raises(WorkspaceViolationError):
        editor.edit_video(video.name, "../output.mp4")
    with pytest.raises(ValueError, match="new MP4"):
        editor.edit_video(video.name, video.name)
    pytest.importorskip("imageio_ffmpeg")
    with pytest.raises(ValueError):
        editor.edit_video(video.name, "failed.mp4")
    assert list(tmp_path.iterdir()) == [video]


def test_video_real_trim_and_silence(tmp_path):
    pytest.importorskip("imageio_ffmpeg")
    source = tmp_path / "camera.mp4"
    _run("-f", "lavfi", "-i", "testsrc2=size=128x96:rate=30:duration=4",
         "-f", "lavfi", "-i", "sine=frequency=460:sample_rate=48000:duration=4",
         "-af", "volume=0:enable='between(t,1,3)'", "-c:v", "libx264", "-c:a", "aac", source)
    original = source.read_bytes()
    editor = VideoEditor(AraniFilesystem(tmp_path))
    result = editor.edit_video(source.name, "short.mp4", cut_silence=True)
    assert result["cuts"] == 1 and 1.5 < result["removed_seconds"] < 1.9
    log = _run(*_input(tmp_path / "short.mp4"), "-f", "null", "-")
    assert "Audio: aac" in log and "Video: h264" in log
    assert re.search(r"Duration: 00:00:02\.[2345]", log)
    editor.edit_video(source.name, "trim.mp4", start_seconds=1, end_seconds=2)
    assert "Duration: 00:00:01.00" in _run(*_input(tmp_path / "trim.mp4"), "-f", "null", "-")
    assert source.read_bytes() == original


def test_two_hundred_edits_keep_stream_durations_aligned(tmp_path):
    pytest.importorskip("imageio_ffmpeg")
    source = tmp_path / "many.mp4"
    _run("-f", "lavfi", "-i", "testsrc2=size=64x64:rate=30:duration=100",
         "-f", "lavfi", "-i", "sine=frequency=700:sample_rate=48000:duration=100",
         "-af", "volume=0:enable='gt(mod(t,0.5),0.21)'", "-c:v", "libx264", "-c:a", "aac", source)
    result = VideoEditor(AraniFilesystem(tmp_path)).edit_video(
        source.name, "many-short.mp4", cut_silence=True, minimum_silence=0.15, padding=0.04)
    assert result["cuts"] == 200
    log = _run(*_input(tmp_path / "many-short.mp4"), "-vf", "showinfo", "-af", "ashowinfo", "-f", "null", "-")
    video = re.findall(r"Parsed_showinfo_.*?pts_time:([0-9.]+)", log)
    audio = re.findall(r"Parsed_ashowinfo_.*?pts_time:([0-9.]+)", log)
    assert abs(float(video[-1]) - float(audio[-1])) < 0.05


@pytest.mark.parametrize("audio", [True, False])
def test_preserve_picture_when_audio_ends_early(tmp_path, audio):
    pytest.importorskip("imageio_ffmpeg")
    source = tmp_path / "short-track.mp4"
    sound = ["-f", "lavfi", "-i", "sine=duration=1"] if audio else []
    _run("-f", "lavfi", "-i", "testsrc2=size=64x64:rate=30:duration=3", *sound, "-c:v", "libx264", source)
    VideoEditor(AraniFilesystem(tmp_path)).edit_video(source.name, "out.mp4")
    log = _run(*_input(tmp_path / "out.mp4"), "-f", "null", "-")
    assert re.search(r"frame=\s*90\b", log)


def test_video_caption_boundaries_and_no_overwrite(tmp_path, monkeypatch):
    pytest.importorskip("imageio_ffmpeg")
    source = tmp_path / "long.mp4"
    _run("-f", "lavfi", "-i", "color=size=32x32:rate=2:duration=65",
         "-f", "lavfi", "-i", "sine=duration=65",
         "-af", "volume=0:enable='between(t,49,51)'", "-c:v", "libx264", source)

    def recognize(self, path, captions):
        assert captions and (tmp_path / path).is_file()
        return {"text": "1\n00:00:00,000 --> 00:00:02,000\n" + "words " * 18}

    monkeypatch.setattr("tools.data_analysis.WorkspaceDataTools.transcribe_wav", recognize)
    editor = VideoEditor(AraniFilesystem(tmp_path))
    result = editor.caption_video(source.name, "speech.srt")
    assert result["cues"] == 4
    text = (tmp_path / "speech.srt").read_text()
    assert re.search(r"3\n00:00:50,0\d\d -->", text)
    assert max(map(len, text.splitlines())) <= 42
    with pytest.raises(ValueError, match="new SRT"):
        editor.caption_video(source.name, "speech.srt")
