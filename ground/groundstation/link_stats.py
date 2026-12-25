"""Counts what the link lost, from the gaps in the telemetry sequence counter."""
from .ccsds import SEQUENCE_MASK

RESTART_MARGIN_MS = 5000  # late packets are never this old
REMEMBERED_GAPS = 1000
QUALITY_WINDOW = 100  # packets


class LinkStats:
    def __init__(self):
        self.received = 0  # second copies of a packet do not count
        self.damaged = 0
        self.missing = 0  # never arrived intact, damaged packets included
        self._expected = 0
        self._span = 0  # packets since the count started, up to QUALITY_WINDOW
        self._latest_ms = None
        self._gaps: dict[int, None] = {}

    def accept(self, sequence: int, time_ms: int) -> bool:
        """Counts a packet. True when it is not the newest: it comes late, or it is a second copy."""
        if self._latest_ms is None or time_ms + RESTART_MARGIN_MS < self._latest_ms:
            # First packet, or the on-board clock went back: start counting from here.
            self._expected = (sequence + 1) & SEQUENCE_MASK
            self._latest_ms = time_ms
            self._span = 1
            self._gaps.clear()
            self.received += 1
            return False
        self._latest_ms = max(self._latest_ms, time_ms)
        ahead = (sequence - self._expected) & SEQUENCE_MASK
        if ahead <= SEQUENCE_MASK // 2:
            self._gaps.pop(sequence, None)  # left from the previous turn of the counter
            for step in range(ahead):
                self._gaps[(self._expected + step) & SEQUENCE_MASK] = None
            self.missing += ahead
            self._span = min(self._span + ahead + 1, QUALITY_WINDOW)
            self._expected = (sequence + 1) & SEQUENCE_MASK
            while len(self._gaps) > REMEMBERED_GAPS:
                del self._gaps[next(iter(self._gaps))]
            self.received += 1
            return False
        if sequence in self._gaps:  # it was late, not lost
            del self._gaps[sequence]
            self.missing -= 1
            self.received += 1
        return True

    def public(self) -> dict:
        return {'received': self.received, 'missing': self.missing, 'damaged': self.damaged,
                'quality': self._quality()}

    def _quality(self) -> float | None:
        """Share of the last packets sent by the spacecraft that arrived."""
        if not self._span:
            return None
        lost = sum((self._expected - age) & SEQUENCE_MASK in self._gaps for age in range(1, self._span + 1))
        return 1 - lost / self._span
