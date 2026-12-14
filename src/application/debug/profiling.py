"""Opt-in rolling measurements. Durations use milliseconds throughout."""

from collections import defaultdict, deque
from collections.abc import Collection
from math import ceil
from time import perf_counter_ns

from src.shared.debug_records import TickTimes
from src.simulation.settings import Simulation

WINDOW = 240


def distribution(values: Collection[float]) -> tuple[float, float, float, float]:
    ordered = sorted(values)

    def at(percent: int) -> float:
        return ordered[ceil(len(ordered) * percent / 100) - 1]

    return at(50), at(95), at(99), ordered[-1]


class Profiler:
    def __init__(self) -> None:
        self.samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=WINDOW))
        self.paused = False
        self.ticks = 0
        self.requested = 0
        self.caps = 0
        self.attempts = 0
        self.over_budget = 0
        self.frames = 0
        self.start = 0

    def begin_frame(self, requested: int) -> None:
        self.ticks = self.attempts = 0
        self.requested = min(requested, Simulation.MAX_TICKS_PER_FRAME)
        self.caps += int(self.requested == Simulation.MAX_TICKS_PER_FRAME)
        self.start = perf_counter_ns()

    def elapsed(self, name: str, start: int) -> None:
        self.samples[name].append((perf_counter_ns() - start) / 1e6)

    def end_frame(self) -> None:
        self.elapsed("Frame", self.start)
        self.frames += 1
        self.over_budget += int(self.samples["Frame"][-1] > 1000 * Simulation.TIMESTEP)

    def tick(self, times: TickTimes) -> None:
        self.ticks += 1
        self.attempts += times.attempts
        self.elapsed("Tick", times.start)
        for name, value in times.stages.items():
            self.samples[name].append(value)
        self.samples["Steer"].append(times.navigation_ns / 1e6)

    def draw(self, start: int, debug_ms: dict[str, float]) -> None:
        self.elapsed("Render", start)
        for key, name in (("world_ui_ms", "Overlay"), ("panels_ms", "Panels")):
            if key in debug_ms:
                self.samples[name].append(debug_ms[key])

    def summary(self) -> dict[str, tuple[float, float, float, float]]:
        return {name: distribution(values) for name, values in self.samples.items() if values}

    def rows(self) -> list[str]:
        rows = [
            f"Ticks {self.ticks}/{self.requested} · cap reached {self.caps}",
            f"Over 16.67 ms   {self.over_budget} / {self.frames}",
            f"Jump / drop trials   {self.attempts}",
            f"# ms ({WINDOW})   p50   p95   p99  peak",
        ]
        for name, values in self.summary().items():
            rows.append(f"{name:<10}" + "".join(f"{v:6.2f}" for v in values))
        rows.extend(
            (
                "Steer is inside Physics",
                "Render includes Overlay and Panels",
                "Frame excludes the limiter",
            )
        )
        return rows
