"""离线自检：造一张题图 + 起一个假 LLM 服务 + 跑 dry-run 全链路。

不联网、不碰浏览器，用来验证：配置加载 → 图片读取 → base64 → HTTP 调用
→ JSON 解析 → 答案映射 → 置信度决策 → 打印。

    python _selftest.py
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
PORT = 18999

CANNED = {
    "question": "已知一元二次方程 x^2 - 5x + 6 = 0，下列哪个是它的解？",
    "type": "multiple",
    "options": [
        {"label": "A", "text": "x = 1"},
        {"label": "B", "text": "x = 2"},
        {"label": "C", "text": "x = 3"},
        {"label": "D", "text": "x = 4"},
    ],
    "option_count": 4,
    "answer_letters": ["B", "C"],
    "answer_text": ["x = 2", "x = 3"],
    "confidence": 0.95,
    "reason": "因式分解得 (x-2)(x-3)=0，故 x=2 或 x=3",
}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        # 校验请求结构，确认是视觉消息
        data = json.loads(body or b"{}")
        msgs = data.get("messages") or []
        has_image = any(
            isinstance(m.get("content"), list)
            and any(p.get("type") == "image_url" for p in m["content"])
            for m in msgs
        )
        assert has_image, "请求里没有 image_url，图片没塞进去"
        payload = json.dumps(
            {"choices": [{"message": {"content": "```json\n"
                                      + json.dumps(CANNED, ensure_ascii=False) + "\n```"}}]},
            ensure_ascii=False,
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *a):
        pass


def make_image(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 420), "white")
    d = ImageDraw.Draw(img)
    font_path = "C:/Windows/Fonts/msyh.ttc"
    try:
        f_big = ImageFont.truetype(font_path, 30)
        f = ImageFont.truetype(font_path, 26)
    except OSError:
        # 非 Windows / 无微软雅黑时退回默认位图字体，自检照样能跑
        f_big = f = ImageFont.load_default()
    d.text((40, 30), "【随堂练习】单选题", font=f_big, fill="black")
    d.text((40, 95), "已知一元二次方程 x² - 5x + 6 = 0，", font=f, fill="black")
    d.text((40, 140), "下列哪个是它的解？", font=f, fill="black")
    for i, t in enumerate(["A. x = 1", "B. x = 2", "C. x = 3", "D. x = 4"]):
        d.text((70, 210 + i * 48), t, font=f, fill="black")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    print(f"[ok] 生成测试题图: {path}")


def main() -> int:
    fixture = ROOT / "fixtures" / "_selftest.png"
    make_image(fixture)

    srv = HTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(0.3)
    print(f"[ok] 假 LLM 服务已监听 127.0.0.1:{PORT}")

    cfg_path = ROOT / "_selftest.config.yaml"
    # 用 settings.load 而不是裸读 config.yaml：开源用户克隆后没有该文件时，
    # load 会自动生成模板再兜底默认值，自检不会第一步就 FileNotFoundError。
    from ykt import settings

    cfg = settings.load(ROOT / "config.yaml")
    cfg._data["llm"]["base_url"] = f"http://127.0.0.1:{PORT}/v1"
    cfg._data["llm"]["api_key"] = "sk-selftest"
    cfg._data["llm"]["model"] = "mock-vision"
    cfg._data["notify"]["enabled"] = False
    cfg._data["notify"]["webhook_url"] = ""  # 自检配置文件绝不能带出真实 webhook
    cfg_path.write_text(
        yaml.safe_dump(cfg._data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    print(f"[ok] 生成自检配置: {cfg_path}")

    import main as app

    try:
        code = app.main(["-c", str(cfg_path), "--dry-run", "-f", str(fixture)])
    finally:
        srv.shutdown()
        # 放 finally：app.main 抛异常时也要清理，别在磁盘上残留配置文件
        cfg_path.unlink(missing_ok=True)
    print("\n[done] dry-run 退出码 =", code)
    print("断言：上面应打印 4 个选项、答案 B,C、置信度 0.95、将点击 [1, 2]")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
