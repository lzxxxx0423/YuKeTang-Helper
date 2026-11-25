"""本地假模型：让整套流程在没有 api_key 时也能演示/联调。

config.yaml 里设 llm.mock: true 就启用。它按题图里的选项个数回一个答案，
并用图片字节哈希做稳定随机——同一张图永远给同一个答案，方便复现。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_PORT = 47990


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw or b"{}")
        except Exception:
            data = {}
        answer = build_answer(_extract_image_b64(data))
        body = json.dumps(
            {"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}],
             "usage": {"mock": True}},
            ensure_ascii=False,
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _extract_image_b64(data: dict) -> str:
    for msg in data.get("messages") or []:
        c = msg.get("content")
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url", "")
                    if "," in url:
                        return url.split(",", 1)[1]
        elif isinstance(c, str) and "base64," in c:
            return c.split("base64,", 1)[1]
    return ""


def _prompt_counts(data: dict) -> int:
    for msg in data.get("messages") or []:
        c = msg.get("content")
        if isinstance(c, str):
            m = re.search(r"选项按钮数量为\s*(\d+)", c)
            if m:
                return int(m.group(1))
    return 0


def build_answer(image_b64: str) -> dict:
    """给出一份格式完全合规的 JSON 答案（内容当然是假的）。"""
    seed = image_b64[:4096] or "empty"
    h = hashlib.sha256(seed.encode()).digest()
    count = 4 if h[0] % 3 else 2
    count = max(2, min(count, 4))
    letters = [chr(ord("A") + i) for i in range(count)]
    pick = letters[h[1] % count]
    texts = {
        "A": "选项 A 的内容",
        "B": "选项 B 的内容",
        "C": "选项 C 的内容",
        "D": "选项 D 的内容",
    }
    return {
        "question": f"【演示模式·假模型】这是一道 {count} 选 1 的示例题，答案固定为 {pick}",
        "type": "single",
        "options": [{"label": L, "text": texts[L]} for L in letters],
        "option_count": count,
        "answer_letters": [pick],
        "answer_text": [texts[pick]],
        "confidence": 0.93,
        "reason": "mock 模型：按图片哈希稳定选一个选项",
        "mock": True,
    }


def start(port: int = DEFAULT_PORT, tries: int = 5) -> tuple[ThreadingHTTPServer, str]:
    """端口被占用时顺延尝试，第二次开演示模式不会再直接 OSError 崩掉。"""
    last_err: Exception | None = None
    for i in range(max(1, tries)):
        p = port + i
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), _Handler)
            threading.Thread(target=srv.serve_forever, daemon=True, name="mock-llm").start()
            return srv, f"http://127.0.0.1:{p}/v1"
        except OSError as e:
            last_err = e
    # 顺延端口也全被占 → 用系统分配的随机端口兜底，别让演示模式直接挂掉
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        p = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True, name="mock-llm").start()
        return srv, f"http://127.0.0.1:{p}/v1"
    except OSError:
        raise SystemExit(f"mock 模型服务启动失败: {last_err}")
