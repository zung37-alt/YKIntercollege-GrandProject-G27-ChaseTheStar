"""Station decision rule (Python mirror of device/esp32/decision.h).
One StationMonitor per station; reset at opening each day."""
import math

class StationMonitor:
    def __init__(self, gap_threshold=-0.10, n_min=30, z=1.96, confirm=1):
        self.gap_threshold = gap_threshold
        self.n_min = n_min
        self.z = z
        self.confirm = confirm      # debounce: the condition must hold on this many consecutive answers
        self.reset()

    def reset(self):
        self.n = 0; self.O = 0.0; self.E = 0.0; self.V = 0.0
        self.hint = False; self.streak = 0

    def update(self, y, e):
        """y = first-try correct (0/1), e = predicted probability. Returns (state, event)."""
        self.n += 1; self.O += y; self.E += e; self.V += e * (1 - e)
        g, lo, hi = self.gap()
        event = ""
        met = self.n >= self.n_min and g <= self.gap_threshold and hi < 0
        self.streak = self.streak + 1 if met else 0
        if not self.hint and self.streak >= self.confirm:
            self.hint = True
            event = "FLAG_ON"
        return ("HINT" if self.hint else "OBSERVE"), event

    def gap(self):
        if self.n == 0:
            return 0.0, 0.0, 0.0
        g = (self.O - self.E) / self.n
        half = self.z * math.sqrt(max(self.V, 1e-9)) / self.n
        return g, g - half, g + half

class RawRateMonitor:
    """B0 decision: flag when running raw accuracy < 55% with n >= 30."""
    def __init__(self, rate_threshold=0.55, n_min=30):
        self.rate_threshold = rate_threshold; self.n_min = n_min; self.reset()
    def reset(self):
        self.n = 0; self.O = 0.0; self.hint = False
    def update(self, y):
        self.n += 1; self.O += y
        event = ""
        if not self.hint and self.n >= self.n_min and self.O / self.n < self.rate_threshold:
            self.hint = True; event = "FLAG_ON"
        return ("HINT" if self.hint else "OBSERVE"), event
