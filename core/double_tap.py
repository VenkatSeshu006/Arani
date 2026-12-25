"""Double-space hotkey state machine (adapted from Jiwa app/double-space.js, MIT)."""

from __future__ import annotations


class DoubleTap:
    """Distinguish intentional double-space toggles (and lone taps) from normal typing."""

    def __init__(self, *, gap_ms: float = 420, tap_ms: float = 300, quiet_ms: float = 250) -> None:
        self.gap_ms = gap_ms
        self.tap_ms = tap_ms
        self.quiet_ms = quiet_ms
        self._key_at = float("-inf")
        self._pair_at = float("-inf")
        self._count: int | None = None
        self.reset()

    def reset(self) -> None:
        self._pressed_at: float | None = None
        self._first: tuple[float, int, bool] | None = None
        self._second = False
        self._settled = True

    def sample(self, *, pressed: bool, count: int, modifiers: bool, now_ms: float) -> str | bool:
        """Return 'double', 'single', or False."""
        if self._count is not None and count != self._count and not pressed and self._pressed_at is None:
            self._key_at = now_ms
        self._count = count
        if modifiers:
            self.reset()
            return False
        if self._first and not pressed and now_ms - self._first[0] > self.gap_ms:
            _, first_count, lone = self._first
            self._first = None
            if lone and count == first_count:
                return "single"
        if pressed and self._pressed_at is None:
            self._pressed_at = now_ms
            self._settled = (now_ms - self._key_at) >= self.quiet_ms
            first = self._first
            self._first = None
            between = (count - first[1]) if first is not None else -1
            if first is not None and now_ms - first[0] <= self.gap_ms and 0 <= between <= 1:
                self._second = True
                return "double"
            return False
        if not pressed and self._pressed_at is not None:
            brief = (now_ms - self._pressed_at) <= self.tap_ms
            if self._second:
                self._pair_at = now_ms
            self._first = (now_ms, count, (now_ms - self._pair_at) > self.gap_ms) if (brief and not self._second and self._settled) else None
            self._pressed_at = None
            self._second = False
        return False
