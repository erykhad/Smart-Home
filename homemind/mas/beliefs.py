"""Przekonania o świecie z czujników — świadomość niepewności.

Każdy odczyt ma czas powstania (`ts` z czujnika, czas symulacji), więc agent wie, ile lat ma
ostatnia informacja, także gdy kanał ją opóźnia (`delay_ms`) albo gubi (`drop`).

`NumericBelief` (temperatura, natężenie światła):
- filtr medianowy z ostatnich `window` próbek (szum gaussowski),
- odrzucanie pojedynczych skoków > `jump` (chyba że powtarzają się `jump_confirm` razy — wtedy to zmiana),
- status: good | stale (za stary) | missing (brak odczytu) | failed (`quality: failed`) |
          stuck (ta sama wartość `stuck_n` razy z rzędu) | implausible (poza zakresem fizycznym).

`BinaryBelief` (ruch, obecność, kontakt): ostatnia wartość, czas ostatniego „true”, zdrowie czujnika.
"""
from __future__ import annotations

import statistics
from collections import deque

USABLE = ("good",)


class NumericBelief:
    def __init__(self, window=5, max_age_s=60.0, jump=3.0, jump_confirm=3, stuck_n=40, lo=None, hi=None):
        self.samples: deque = deque(maxlen=window)
        self.max_age_s = max_age_s
        self.jump = jump
        self.jump_confirm = jump_confirm
        self.stuck_n = stuck_n
        self.lo, self.hi = lo, hi
        self.last_ts: float | None = None
        self.last_raw = None
        self.same_count = 0
        self.outliers = 0
        self.failed = False
        self.rejected = 0

    def add(self, ts: float, value, quality: str | None = "good"):
        if self.last_ts is not None and ts < self.last_ts:
            return  # spóźniona próbka starsza niż już znana (opóźnienie z jitterem)
        if quality == "failed" or value is None:
            self.failed = True
            self.last_ts = ts
            return
        self.failed = False
        v = float(value)
        if self.last_raw is not None and v == self.last_raw:
            self.same_count += 1
        else:
            self.same_count = 1
        self.last_raw = v
        self.last_ts = ts
        if self.lo is not None and not (self.lo <= v <= self.hi):
            self.rejected += 1
            return
        if self.jump and len(self.samples) >= 3:
            med = statistics.median(x for _, x in self.samples)
            if abs(v - med) > self.jump:
                self.outliers += 1
                if self.outliers < self.jump_confirm:
                    self.rejected += 1
                    return
                self.samples.clear()  # skok potwierdzony: nowy poziom
        self.outliers = 0
        self.samples.append((ts, v))

    def status(self, now: float) -> str:
        if self.last_ts is None:
            return "missing"
        if self.failed:
            return "failed"
        if self.stuck_n and self.same_count >= self.stuck_n:
            return "stuck"
        if not self.samples:
            return "implausible"
        if now - self.samples[-1][0] > self.max_age_s:
            return "stale"
        return "good"

    def age(self, now: float) -> float | None:
        return None if not self.samples else now - self.samples[-1][0]

    def value(self, now: float):
        """Filtrowana wartość albo None, gdy nie wolno na niej decydować (za stara / awaria)."""
        if self.status(now) != "good":
            return None
        return statistics.median(x for _, x in self.samples)

    def describe(self, now: float) -> dict:
        v = self.value(now)
        a = self.age(now)
        return {"value": None if v is None else round(v, 2), "status": self.status(now),
                "age_s": None if a is None else round(a)}


class BinaryBelief:
    def __init__(self, period_s=2.0, silence_s=30.0):
        self.period_s = period_s
        self.silence_s = silence_s
        self.value = None
        self.confidence = None
        self.last_ts: float | None = None
        self.last_true_ts: float | None = None
        self.false_streak = 0
        self.failed = False
        self.true_times: deque = deque(maxlen=200)

    def add(self, ts: float, value, quality: str | None = "good", confidence=None):
        if self.last_ts is not None and ts < self.last_ts:
            return
        self.last_ts = ts
        if quality == "failed" or value is None:
            self.failed = True
            return
        self.failed = False
        self.value = value
        self.confidence = confidence
        positive = value is True and (confidence is None or confidence >= 0.5)
        if positive:
            self.last_true_ts = ts
            self.true_times.append(ts)
            self.false_streak = 0
        elif value is False and (confidence is None or confidence >= 0.5):
            self.false_streak += 1

    def status(self, now: float) -> str:
        if self.last_ts is None:
            return "missing"
        if self.failed:
            return "failed"
        if self.silence_s and now - self.last_ts > self.silence_s:
            return "stale"
        return "good"

    def true_count(self, now: float, window_s: float) -> int:
        """Ile pozytywnych próbek w ostatnich window_s sekundach (aktywność vs. pojedyncze fałszywe wyzwolenia)."""
        return sum(1 for t in self.true_times if now - t <= window_s)

    def true_age(self, now: float) -> float | None:
        return None if self.last_true_ts is None else now - self.last_true_ts
