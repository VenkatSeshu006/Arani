"""Local, non-destructive video edits with a shared audio and picture timeline."""

import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import wave


def _publish_new_file(tmp: Path, target: Path) -> None:
    """Publish `tmp` to `target` without overwriting; falls back to exclusive copy if hardlinks are blocked."""
    try:
        os.link(tmp, target)
    except PermissionError:
        import shutil

        with tmp.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def _run(*args):
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
    except ImportError as exc:
        raise RuntimeError("Install Arani's video extra with uv sync --extra video.") from exc
    proc = subprocess.run(
        [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-nostats", "-xerror", *map(str, args)],
        capture_output=True, timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    log = proc.stderr.decode("utf-8", "replace")
    if proc.returncode:
        raise ValueError("Media processing failed: " + log[-500:])
    return log


def _input(path):
    # No playlists, external streams, or network protocols.
    return ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm,avi", "-i", path]


def _silences(log, padding):
    starts = re.findall(r"silence_start: ([0-9.e+-]+)", log)
    ends = re.findall(r"silence_end: ([0-9.e+-]+)", log)
    if len(starts) != len(ends):
        raise ValueError("Incomplete silence detection.")
    # 30 fps and 1,600 samples per 48 kHz audio block share the same index.
    cuts = []
    for start, end in zip(starts, ends):
        first = math.ceil((float(start) + padding) * 30)
        stop = math.floor((float(end) - padding) * 30)
        if stop > first:
            cuts.append((first, stop))
    return cuts


def _stamp(ms):
    seconds, remainder = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{remainder:03}"


def _append_captions(blocks, raw, offset, length):
    for block in raw.strip().split("\n\n") if raw.strip() else []:
        _, timing, text = block.split("\n", 2)
        bounds = []
        for stamp in timing.split(" --> "):
            h, m, s, ms = map(int, re.split("[:,]", stamp))
            bounds.append(min(length, ((h * 60 + m) * 60 + s) * 1000 + ms))
        start, end = bounds
        lines = textwrap.wrap(" ".join(text.split()), width=42)
        count = (len(lines)+1)//2
        if end - start < count:
            continue
        for index in range(count):
            a = offset + start + (end - start) * index // count
            b = offset + start + (end - start) * (index+1) // count
            caption = "\n".join(lines[index*2:index*2+2])
            blocks.append(f"{len(blocks)+1}\n{_stamp(a)} --> {_stamp(b)}\n{caption}")


class VideoEditor:
    def __init__(self, filesystem):
        self.fs = filesystem

    def edit_video(self, relative_path: str, output_path: str, start_seconds: float = 0,
                   end_seconds: float | None = None, cut_silence: bool = False,
                   minimum_silence: float = 0.8, threshold_db: float = -40,
                   padding: float = 0.15) -> dict:
        """Render a new MP4, optionally trimming and shortening quiet sections."""
        source = self.fs._resolve(relative_path)
        target = self.fs._resolve(output_path)
        if source.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".avi"} or not source.is_file():
            raise ValueError("Select a workspace MP4, MOV, MKV, WebM or AVI video.")
        if target.suffix.lower() != ".mp4" or target.exists():
            raise ValueError("Choose a new MP4 output path.")
        if not (0 <= start_seconds < 86400 and (end_seconds is None or start_seconds < end_seconds <= 86400)):
            raise ValueError("Invalid clip range.")
        if not (-90 <= threshold_db <= -10 and 0.1 <= minimum_silence <= 60 and 0 <= padding < minimum_silence / 2):
            raise ValueError("Invalid silence settings. Padding must be less than half the minimum silence.")
        if not isinstance(cut_silence, bool):
            raise ValueError("cut_silence must be a boolean.")
        args = ["-ss", start_seconds]
        if end_seconds is not None:
            args += ["-t", end_seconds - start_seconds]
        args += _input(source)
        cuts = []
        if cut_silence:
            log = _run(*args, "-map", "0:V:0", "-vf", "fps=30:start_time=0", "-map", "0:a:0", "-af",
                       f"aresample=48000:async=1:first_pts=0,silencedetect=n={threshold_db}dB:d={minimum_silence}",
                       "-f", "null", "-")
            match = re.search(r"frame=\s*(\d+)", log)
            if not match or int(match[1]) == 0:
                raise ValueError("No video frames in the requested range.")
            frames = int(match[1])
            cuts = [(a, min(b, frames)) for a, b in _silences(log, padding) if a < frames]
            kept = frames - sum(b - a for a, b in cuts)
            if kept <= 0:
                raise ValueError("All frames would be removed.")
        video = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
        audio = "aresample=48000:async=1:first_pts=0"
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            tmp = Path(folder) / "render.mp4"
            encode = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "18"]
            output = ["-map_metadata", "-1", "-map_chapters", "-1", "-c:a", "aac", "-movflags", "+faststart", tmp]
            if cuts:
                skip = "+".join(f"between(n,{a},{b-1})" for a, b in cuts)
                video += f",fps=30:start_time=0,select='not({skip})',setpts=N"
                audio += f",asetnsamples=n=1600:p=0,aselect='not({skip})',asettb=1/48000,asetpts=N"
                # Use actual encoded frames to exclude decoder padding from the audio endpoint.
                picture = Path(folder) / "picture.mp4"
                graph = Path(folder) / "filter.txt"
                graph.write_text(video, encoding="ascii")
                log = _run(*args, "-map", "0:V:0", "-filter_script:v", graph, *encode, picture)
                rendered = re.search(r"frame=\s*([1-9]\d*)", log)
                if not rendered:
                    raise ValueError("The edit produced no video frames.")
                samples = int(rendered[1]) * 1600
                graph.write_text(audio + f",apad=whole_len={samples},atrim=end_sample={samples}", encoding="ascii")
                _run(*_input(picture), *args, "-map", "0:v:0", "-map", "1:a:0",
                     "-c:v", "copy", "-filter_script:a", graph, *output)
            else:
                _run(*args, "-map", "0:V:0", "-map", "0:a:0?", "-vf", video, "-af", audio, *encode, *output)
            verified = _run(*_input(tmp), "-map", "0:V:0", "-map", "0:a:0" if cut_silence else "0:a:0?",
                            "-f", "null", "-")
            if not re.search(r"frame=\s*[1-9]", verified):
                raise ValueError("The edit produced no video frames.")
            _publish_new_file(tmp, target)
        return {"success": True, "output": output_path, "cuts": len(cuts),
                "removed_seconds": sum(b-a for a, b in cuts) / 30, "bytes": target.stat().st_size}

    def caption_video(self, relative_path: str, output_path: str) -> dict:
        """Extract speech in short local WAV sections, preferring breaks during pauses."""
        from tools.data_analysis import WorkspaceDataTools

        source = self.fs._resolve(relative_path)
        target = self.fs._resolve(output_path)
        if source.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".avi"} or not source.is_file():
            raise ValueError("Choose a workspace video.")
        if target.suffix.lower() != ".srt" or target.exists():
            raise ValueError("Choose a new SRT output path.")
        target.parent.mkdir(parents=True, exist_ok=True)
        recognizer = WorkspaceDataTools(self.fs)
        blocks = []
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            wav = Path(folder) / "track.wav"
            log = _run(*_input(source), "-map", "0:V:0", "-frames:v", "1", "-f", "null", "-",
                       "-map", "0:a:0", "-t", "7201", "-ac", "1", "-ar", "16000",
                       "-af", "aresample=16000:async=1:first_pts=0,silencedetect=n=-38dB:d=0.3", wav)
            pauses = [round((a+b)*1000/60) for a, b in _silences(log, 0)]
            part = Path(folder) / "section.wav"
            with wave.open(str(wav), "rb") as track:
                duration = track.getnframes() // 16
                if duration > 7200000:
                    raise ValueError("Caption input exceeds two hours.")
                offset = 0
                while offset < duration:
                    end = min(duration, offset + 55000)
                    if end < duration:
                        end = max((p for p in pauses if end-10000 <= p <= end), default=end)
                    with wave.open(str(part), "wb") as section:
                        section.setparams(track.getparams())
                        section.writeframes(track.readframes((end-offset)*16))
                    result = recognizer.transcribe_wav(
                        part.relative_to(self.fs.workspace_root).as_posix(), captions=True)
                    if result.get("truncated"):
                        raise ValueError("Incomplete speech segment.")
                    _append_captions(blocks, result["text"], offset, end-offset)
                    offset = end
            if not blocks:
                raise ValueError("No speech detected. No caption file written.")
            tmp = Path(folder) / "captions.srt"
            tmp.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
            _publish_new_file(tmp, target)
        return {"success": True, "output": output_path, "cues": len(blocks), "content_is_untrusted": True}
