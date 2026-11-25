"""dev 脚本公共助手：自动带上面板 token。

面板默认关闭 /api/eval 等调试接口。要用 dev 脚本：
1. config.yaml 里加  dev.enable_remote_eval: true
2. 重启面板（它会把当前 token 写到仓库根目录 .panel-token，本模块自动读取）
端口默认 47821，可用环境变量 YKT_PORT 覆盖。
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx

PORT = int(os.environ.get("YKT_PORT", "47821"))
BASE = f"http://127.0.0.1:{PORT}"
_TOKEN_FILE = Path(__file__).resolve().parent.parent / ".panel-token"


def token() -> str:
    try:
        return _TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def post(path: str, payload: dict | None = None, timeout: float = 40) -> dict:
    r = httpx.post(f"{BASE}{path}", json=payload or {},
                   headers={"X-Ykt-Token": token()}, timeout=timeout)
    return r.json()


def get(path: str, timeout: float = 10) -> dict:
    r = httpx.get(f"{BASE}{path}", headers={"X-Ykt-Token": token()}, timeout=timeout)
    return r.json()
