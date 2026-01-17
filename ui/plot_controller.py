from __future__ import annotations

from collections import deque
from typing import Dict, List, Tuple


class PlotController:
    def __init__(self, max_points: int = 300) -> None:
        self.set_history_size(max_points)

    def set_history_size(self, n: int) -> None:
        self.max_points = n
        self.history_x = deque(maxlen=n)  # time labels
        self.history_y: Dict[int, deque] = {i: deque(maxlen=n) for i in range(64)}

    def clear(self) -> None:
        self.history_x.clear()
        for i in range(64):
            self.history_y[i].clear()

    def push(self, tlabel: str, temps: List[float]) -> None:
        self.history_x.append(tlabel)
        for i, v in enumerate(temps):
            if i < 64:
                self.history_y[i].append(v)

    def get_series(self, idx: int) -> Tuple[List[str], List[float]]:
        xs = list(self.history_x)
        ys = list(self.history_y[idx])
        return xs, ys

    def minmax(self, idx: int) -> Tuple[float | None, float | None]:
        ys = list(self.history_y[idx])
        if not ys:
            return None, None
        return min(ys), max(ys)
