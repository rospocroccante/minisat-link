"""Limit checks on housekeeping, done on the ground. The spacecraft protects itself without them."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    critical_low: float | None = None
    warning_low: float | None = None
    warning_high: float | None = None
    critical_high: float | None = None

    def check(self, value: float) -> tuple[str, float] | None:
        """The worst limit that the value breaks, as (level, limit)."""
        for level, low, high in (('critical', self.critical_low, self.critical_high),
                                 ('warning', self.warning_low, self.warning_high)):
            if low is not None and value < low:
                return level, low
            if high is not None and value > high:
                return level, high
        return None


LIMITS = {
    # Below 7200 mV payload mode is refused. The spacecraft goes to safe mode by itself at 6800 mV:
    # critical comes a little earlier, so that the operator can act first.
    'battery_mv': Limit(critical_low=6900, warning_low=7200),
    'temperature_c': Limit(critical_low=-10, warning_low=0, warning_high=35, critical_high=45),
    # The spacecraft may forget which commands it ran when it reboots.
    'storage_errors': Limit(critical_high=0),
}


class Monitor:
    def __init__(self, limits: dict[str, Limit]):
        self.limits = limits
        self._active: dict[str, dict] = {}

    def update(self, sample: dict) -> bool:
        """Checks one sample. True when an alarm started, changed level or cleared."""
        before = dict(self._active)
        for parameter, limit in self.limits.items():
            broken = limit.check(sample[parameter])
            if broken is None:
                self._active.pop(parameter, None)
                continue
            level, value = broken
            if self._active.get(parameter, {}).get('level') != level:
                self._active[parameter] = {'parameter': parameter, 'level': level, 'limit': value,
                                           'since': sample['received_at']}
        return self._active != before

    def active(self) -> list[dict]:
        return list(self._active.values())
