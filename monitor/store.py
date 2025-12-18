from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from threading import Lock
from typing import Deque, Dict, List, Optional


@dataclass(frozen=True)
class Sample:
    ts: float
    values: Dict[str, float]


class TimeSeriesStore:
    def __init__(self, max_points: int) -> None:
        self._samples: Deque[Sample] = deque(maxlen=max_points)
        self._lock = Lock()

    def append(self, sample: Sample) -> None:
        with self._lock:
            self._samples.append(sample)

    def latest(self) -> Optional[Sample]:
        with self._lock:
            return self._samples[-1] if self._samples else None

    def snapshot(self) -> List[Sample]:
        with self._lock:
            return list(self._samples)
