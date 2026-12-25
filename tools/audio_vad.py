"""Energy VAD, silence gate, noise-tag cleaner, stop words, speech fragments,
and a long-lived Windows System.Speech speaker with echo-mute tail.

Adapted from Open Skydive (MIT).
"""

from __future__ import annotations

import array
import math
import queue
import re
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

SILENCE_DBFS = -55.0
MIC_TAIL_S = 0.6

_TAGS_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")

_STOP_WORDS_RAW = (
    # English
    "stop", "stop it", "stop now", "stop that", "stop stop",
    "cancel", "cancel that", "cancel it", "abort", "halt",
    "never mind", "nevermind", "freeze",
    # French / Spanish / Portuguese / German
    "arrete", "arrête", "arretez", "arrêtez", "annule", "annuler",
    "para", "pare", "detente", "alto", "cancela", "basta", "parar",
    "stopp", "abbrechen", "aufhören", "hör auf",
    # Arabic / Hindi / CJK / Russian
    "توقف", "وقف", "قف", "أوقف", "اوقف", "كفى", "إلغاء", "الغاء",
    "रुको", "बंद करो", "रुक जाओ",
    "停", "停止", "停下", "取消", "止めて", "やめて", "ストップ",
    "멈춰", "그만", "정지", "стоп", "остановись", "хватит", "отмена",
)


def _norm_stop(text: str) -> str:
    s = unicodedata.normalize("NFD", text.replace("’", "'").lower())
    s = "".join(
        " " if unicodedata.category(ch)[0] == "P" and ch not in "'-" else ch
        for ch in s
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(s.split()).strip(" '-")


_STOP_WORDS = {_norm_stop(w) for w in _STOP_WORDS_RAW}
_POLITE = r"hey|ok|okay|please|arani|s'il te plait|por favor|bitte|من فضلك"
_LEAD_RE = re.compile(rf"^(?:(?:{_POLITE})\s+)+")
_TRAIL_RE = re.compile(rf"(?:\s+(?:{_POLITE}))+$")

_INCOMPLETE_RE = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?"
    r"(?:(?:open|launch|start|close|type|write|search|click|press)(?: the)?|(?:let['’]s )?go to)",
    re.IGNORECASE,
)


def rms_dbfs(pcm: bytes) -> float:
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if not samples:
        return -120.0
    mean_sq = sum(x * x for x in samples) / len(samples)
    if mean_sq <= 0:
        return -120.0
    return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)


def heard_speech(pcm: bytes, rate: int = 16000) -> bool:
    step = max(2, int(rate * 0.03) * 2)
    return any(rms_dbfs(pcm[i : i + step]) > SILENCE_DBFS for i in range(0, len(pcm), step))


def clean_transcript(text: str) -> str:
    """Drop non-speech markers like [BLANK_AUDIO], (coughing), and music symbols."""
    words = _TAGS_RE.sub(" ", text or "")
    if not any(unicodedata.category(ch)[0] in "LN" for ch in words):
        return ""
    return " ".join(words.split())


def is_stop(text: str) -> bool:
    """True only when the entire utterance is a stop command."""
    s = _norm_stop(clean_transcript(text))
    s = _TRAIL_RE.sub("", _LEAD_RE.sub("", s)).strip()
    if s in _STOP_WORDS:
        return True
    parts = s.split()
    return len(parts) > 1 and len(set(parts)) == 1 and parts[0] in _STOP_WORDS


@dataclass
class VADEvent:
    kind: str  # start | speech | end
    pcm: bytes = b""
    t: float = 0.0


@dataclass
class EnergyVAD:
    rate: int = 16000
    margin_db: float = 12.0
    min_db: float = -45.0
    start_ms: int = 90
    hangover_ms: int = 500
    max_utterance_s: float = 20.0
    noise_db: float = -60.0
    _voiced_samples: int = 0
    _silent_samples: int = 0
    _active: bool = False
    _buf: bytearray = field(default_factory=bytearray)
    _pre: list[bytes] = field(default_factory=list)
    _total_samples: int = 0

    @property
    def _t(self) -> float:
        return self._total_samples / max(self.rate, 1)

    def feed(self, pcm: bytes) -> list[VADEvent]:
        samples = len(pcm) // 2
        self._total_samples += samples
        db = rms_dbfs(pcm)
        voiced = db > max(self.min_db, self.noise_db + self.margin_db)
        if not voiced and not self._active:
            self.noise_db = 0.95 * self.noise_db + 0.05 * db
        out: list[VADEvent] = []
        if not self._active:
            self._pre = (self._pre + [pcm])[-10:]
            self._voiced_samples = self._voiced_samples + samples if voiced else 0
            if self._voiced_samples * 1000 >= self.start_ms * self.rate:
                self._active = True
                self._silent_samples = 0
                self._buf = bytearray(b"".join(self._pre))
                out.append(VADEvent("start", t=self._t))
            return out
        self._buf.extend(pcm)
        self._silent_samples = 0 if voiced else self._silent_samples + samples
        out.append(VADEvent("speech", bytes(self._buf), self._t))
        if (
            self._silent_samples * 1000 >= self.hangover_ms * self.rate
            or len(self._buf) / 2 / self.rate >= self.max_utterance_s
        ):
            out.append(VADEvent("end", bytes(self._buf), self._t))
            self._active = False
            self._voiced_samples = 0
            self._buf = bytearray()
            self._pre = []
        return out

    def flush(self) -> list[VADEvent]:
        if self._active and self._buf:
            self._active = False
            pcm, self._buf = bytes(self._buf), bytearray()
            return [VADEvent("end", pcm, self._t)]
        return []


class SpeechFragments:
    """Hold unfinished spoken fragments briefly and stitch continuations onto them."""

    def __init__(self, timeout_s: float = 5.0, clock: Callable[[], float] = time.monotonic):
        self.timeout_s = float(timeout_s)
        self._clock = clock
        self.pending = ""
        self.deadline = 0.0

    def __call__(self, text: str) -> str:
        now = self._clock()
        previous, self.pending = self.pending, ""
        if is_stop(text) or text.casefold().rstrip(".!?") == "stop listening":
            return text
        if previous and now <= self.deadline:
            text = f"{previous} {text}".strip()
        phrase = text.rstrip(".!? ,…")
        if (
            _INCOMPLETE_RE.fullmatch(phrase)
            or text.endswith(("...", "…"))
            or re.search(r"\b(?:and|then|send (?:a )?message to|go to|search for|write (?:a|an|the))$", phrase, re.IGNORECASE)
        ):
            self.pending = phrase
            self.deadline = now + self.timeout_s
            return ""
        return text


WINDOWS_SPEAK_LOOP = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$s.Rate = 1;"
    "while (($l = [Console]::In.ReadLine()) -ne $null) {"
    "  if ($l.Trim()) { $s.Speak($l) }"
    "  [Console]::Out.WriteLine('spoken'); [Console]::Out.Flush()"
    "}"
)


class Speaker:
    """Serializes spoken replies on a worker thread with a 0.6s echo-mute tail."""

    def __init__(
        self,
        speak_one: Callable[[str], None],
        name: str = "speaker",
        close: Callable[[], None] | None = None,
    ):
        self.name = name
        self._speak_one = speak_one
        self._close = close
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._active = threading.Event()
        self._quiet_at = 0.0
        self._thread = threading.Thread(target=self._worker, name="arani-speaker", daemon=True)
        self._thread.start()

    def say(self, text: str) -> None:
        cleaned = " ".join(str(text or "").split())
        if cleaned:
            self._lines.put(cleaned)

    def speaking(self) -> bool:
        return self._active.is_set() or not self._lines.empty() or time.monotonic() < self._quiet_at

    def close(self, wait_s: float = 5.0) -> None:
        deadline = time.monotonic() + wait_s
        while self.speaking() and time.monotonic() < deadline:
            time.sleep(0.05)
        self._lines.put(None)
        self._thread.join(timeout=1.0)
        if self._close:
            self._close()

    def _worker(self) -> None:
        while (line := self._lines.get()) is not None:
            self._active.set()
            try:
                self._speak_one(line)
            except Exception:
                pass
            finally:
                self._quiet_at = time.monotonic() + MIC_TAIL_S
                self._active.clear()


def create_windows_speaker() -> Speaker | None:
    """Start one long-lived hidden PowerShell SpeechSynthesizer process on Windows."""
    if sys.platform != "win32":
        return None
    proc = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SPEAK_LOOP],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    def _speak_one(text: str) -> None:
        assert proc.stdin and proc.stdout
        proc.stdin.write(text + "\n")
        proc.stdin.flush()
        proc.stdout.readline()

    def _close() -> None:
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()

    return Speaker(_speak_one, "Windows System.Speech", _close)
