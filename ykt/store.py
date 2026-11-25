"""留痕：SQLite 答题历史 + runs 目录。"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    run_dir TEXT NOT NULL,
    img_hash TEXT NOT NULL,
    src TEXT,
    question TEXT,
    options_json TEXT,
    model_answer TEXT,
    picked_indexes TEXT,
    confidence REAL,
    status TEXT,
    latency_ms INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_ts ON answers(ts);
CREATE INDEX IF NOT EXISTS idx_hash ON answers(img_hash);
"""


class Store:
    def __init__(self, db_path: Path, runs_dir: Path):
        self.runs_dir = runs_dir
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---------- run 目录 ----------
    def new_run_dir(self, tag: str = "q") -> Path:
        # 毫秒级时间戳 + 冲突递增：dry-run 批量回放 / mock 秒回时，
        # 同一秒内的两道题不再挤进同一个目录互相覆盖留痕。
        now = datetime.now()
        base = now.strftime("%Y%m%d-%H%M%S") + f"-{now.microsecond // 1000:03d}"
        d = self.runs_dir / f"{base}-{tag}"
        n = 1
        while d.exists():
            n += 1
            d = self.runs_dir / f"{base}-{n}-{tag}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def write_meta(run_dir: Path, meta: dict[str, Any]) -> None:
        (run_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ---------- 记录 ----------
    def record(
        self,
        *,
        run_dir: Path,
        img_hash: str,
        src: str,
        question: str,
        options: Any,
        model_answer: str,
        picked: Any,
        confidence: float,
        status: str,
        latency_ms: int,
        error: str = "",
    ) -> None:
        self.conn.execute(
            "INSERT INTO answers (ts, run_dir, img_hash, src, question, options_json,"
            " model_answer, picked_indexes, confidence, status, latency_ms, error)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                str(run_dir),
                img_hash,
                src,
                question,
                json.dumps(options, ensure_ascii=False),
                model_answer,
                json.dumps(picked, ensure_ascii=False),
                float(confidence),
                status,
                int(latency_ms),
                error,
            ),
        )
        self.conn.commit()

    def recent(self, limit: int = 20) -> list[tuple]:
        return self.conn.execute(
            "SELECT ts, confidence, status, model_answer, question, picked_indexes"
            " FROM answers ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    # ---------- 清理 ----------
    def prune(self, keep_days: int) -> int:
        if keep_days <= 0:
            return 0
        cutoff = time.time() - keep_days * 86400
        removed = 0
        for d in self.runs_dir.iterdir():
            if d.is_dir() and d.stat().st_mtime < cutoff:
                for f in d.iterdir():
                    try:
                        f.unlink()
                    except OSError:
                        pass
                try:
                    d.rmdir()
                    removed += 1
                except OSError:
                    pass
        return removed

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
