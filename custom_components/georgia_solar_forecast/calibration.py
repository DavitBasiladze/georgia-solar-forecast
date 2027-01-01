"""Conservative optional hourly calibration; never controls the inverter."""
from __future__ import annotations

from datetime import UTC, timedelta
from dataclasses import dataclass
from .model import HOUR, learning_factor

MAX_GAP = 150
MIN_COVERAGE = 0.95 * 3600

@dataclass
class Bucket:
    start: object
    baseline: float | None = None
    seconds: float = 0.0
    wh: float = 0.0
    valid: bool = True

class Calibrator:
    def __init__(self, ratios=None):
        self.ratios = list(ratios or [])[-48:]
        self.previous = None
        self.bucket = None

    @property
    def factor(self):
        return learning_factor(self.ratios)

    def _finish(self):
        b = self.bucket
        if not b or not b.valid or b.seconds < MIN_COVERAGE or not b.baseline or b.baseline < 300:
            return False
        ratio = b.wh / b.baseline
        if 0.5 <= ratio <= 1.5:
            self.ratios = (self.ratios + [ratio])[-48:]
            return True
        return False

    def sample(self, now, watts, unrestricted, forecast):
        """Integrate consecutive valid readings; split at hour boundaries."""
        now = now.astimezone(UTC)
        hour = now.replace(minute=0, second=0, microsecond=0)
        accepted = False
        valid = unrestricted and watts is not None and watts >= 0
        if self.bucket is None:
            row = forecast.at(now) if forecast else None
            self.bucket = Bucket(hour, row.hybrid_wh if row and (now-hour).total_seconds() <= MAX_GAP else None)
        if self.previous:
            prev_time, prev_watts, prev_valid = self.previous
            span = (now - prev_time).total_seconds()
            if 0 < span <= MAX_GAP and valid and prev_valid:
                # Trapezoid integration, split on exact hour boundaries.
                cursor = prev_time
                while cursor < now:
                    current_hour = cursor.replace(minute=0, second=0, microsecond=0)
                    stop = min(now, current_hour + HOUR)
                    if self.bucket.start != current_hour:
                        accepted |= self._finish()
                        row = forecast.at(cursor) if forecast else None
                        self.bucket = Bucket(current_hour, row.hybrid_wh if row else None)
                    a = (cursor-prev_time).total_seconds()/span
                    b = (stop-prev_time).total_seconds()/span
                    avg = prev_watts + (watts-prev_watts)*(a+b)/2
                    secs = (stop-cursor).total_seconds()
                    self.bucket.seconds += secs
                    self.bucket.wh += avg * secs / 3600
                    cursor = stop
            else:
                self.bucket.valid = False
        if self.bucket.start != hour:
            accepted |= self._finish()
            row = forecast.at(now) if forecast else None
            self.bucket = Bucket(hour, row.hybrid_wh if row and (now-hour).total_seconds() <= MAX_GAP else None)
        if not valid:
            self.bucket.valid = False
        self.previous = now, watts, valid
        return accepted
