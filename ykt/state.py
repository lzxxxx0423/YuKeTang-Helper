"""运行时状态：给控制面板看的活数据（日志环形缓冲 / 统计 / 答题历史）。"""

from __future__ import annotations

import collections
import logging
import threading
from datetime import datetime
from typing import Any


class State:
    def __init__(self, capacity: int = 400):
        self._lock = threading.Lock()
        self._logs: collections.deque[dict[str, Any]] = collections.deque(maxlen=capacity)
        self.mode = "idle"          # idle | watching | calibrating | stopping
        self.started_at: str = ""
        self.stage: str = "未启动"
        self.stats: dict[str, int] = {"tick": 0, "detected": 0, "processed": 0, "skipped": 0}
        self.last_question: dict[str, Any] = {}
        self.history: collections.deque[dict[str, Any]] = collections.deque(maxlen=50)
        self.session_alive = False
        self.error: str = ""
        self.extra: dict[str, Any] = {}

    # ---------- 日志 ----------
    def log(self, level: str, msg: str) -> None:
        with self._lock:
            self._logs.append({
                "ts": datetime.now().strftime("%H:%M:%S"),
                "level": level,
                "msg": msg,
            })

    def logs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._logs)[-limit:]

    # ---------- 状态 ----------
    def set(self, **kw) -> None:
        with self._lock:
            known = {k: v for k, v in kw.items() if hasattr(self, k)}
            for k, v in known.items():
                if isinstance(getattr(self, k), dict) and isinstance(v, dict):
                    getattr(self, k).update(v)
                else:
                    setattr(self, k, v)
            rest = {k: v for k, v in kw.items() if k not in known}
            if rest:
                self.extra.update(rest)

    def push_history(self, item: dict[str, Any]) -> None:
        with self._lock:
            self.history.appendleft(item)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mode": self.mode,
                "stage": self.stage,
                "started_at": self.started_at,
                "stats": dict(self.stats),
                "last_question": dict(self.last_question),
                "history": list(self.history)[:20],
                "session_alive": self.session_alive,
                "error": self.error,
                "log_count": len(self._logs),
                "extra": dict(self.extra),
            }


class StateLogHandler(logging.Handler):
    """把日志同时灌进 State，面板就能滚动显示。"""

    def __init__(self, state: State):
        super().__init__()
        self.state = state

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.state.log(record.levelname, self.format(record))
        except Exception:
            pass
