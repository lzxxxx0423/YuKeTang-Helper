"""端到端自检：浏览器真点击 + 假 LLM。验证 抓图→识别→决策→点选项→点提交→留痕。

    python _selftest_e2e.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

ASSET_PORT = 18990
LLM_PORT = 18991

CANNED = {
    "question": "2 + 2 = ?",
    "type": "single",
    "options": [
        {"label": "A", "text": "3"},
        {"label": "B", "text": "4"},
        {"label": "C", "text": "5"},
        {"label": "D", "text": "6"},
    ],
    "option_count": 4,
    "answer_letters": ["B"],
    "answer_text": ["4"],
    "confidence": 0.97,
    "reason": "2+2=4",
}


class AssetHandler(BaseHTTPRequestHandler):
    png: bytes = b""

    def do_GET(self):
        if self.path.startswith("/q.png"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(self.png)))
            self.end_headers()
            self.wfile.write(self.png)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):
        pass


class LlmHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps({"choices": [{"message": {"content": json.dumps(CANNED, ensure_ascii=False)}}]},
                          ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def make_png() -> bytes:
    import io

    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (700, 340), "white")
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 28)
    except OSError:
        f = ImageFont.load_default()
    d.text((30, 25), "Q: 2 + 2 = ?", font=f, fill="black")
    for i, t in enumerate(["A. 3", "B. 4", "C. 5", "D. 6"]):
        d.text((60, 100 + i * 50), t, font=f, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


HTML = """<!doctype html><html><head><meta charset="utf-8"><title>假课堂</title>
<style>.option-item{border:1px solid #ccc;padding:10px;margin:6px;width:280px;cursor:pointer}
.option-item.sel{background:#cfc}.wrap{padding:24px}</style></head>
<body><div class="wrap">
<div class="user-avatar">student</div>
<div class="exercise">
  <img id="qimg" src="http://127.0.0.1:%d/q.png">
  <div class="option-item" data-i="0">A. 3</div>
  <div class="option-item" data-i="1">B. 4</div>
  <div class="option-item" data-i="2">C. 5</div>
  <div class="option-item" data-i="3">D. 6</div>
  <button class="submit-btn">提交</button>
</div></div>
<script>
document.querySelectorAll('.option-item').forEach(el => el.addEventListener('click', () => {
  document.querySelectorAll('.option-item').forEach(x => x.classList.remove('sel'));
  el.classList.add('sel');
  window.__picked = el.dataset.i;
}));
document.querySelector('.submit-btn').addEventListener('click', () => { window.__submitted = true; });
</script></body></html>""" % ASSET_PORT


async def main_async() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    log = logging.getLogger("e2e")

    AssetHandler.png = make_png()
    a = HTTPServer(("127.0.0.1", ASSET_PORT), AssetHandler)
    l = HTTPServer(("127.0.0.1", LLM_PORT), LlmHandler)
    for s in (a, l):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    time.sleep(0.3)
    log.info("假资源/假模型服务已就绪")

    from ykt import settings
    from ykt.browser import Browser
    from ykt.notify import Notifier
    from ykt.pipeline import Pipeline
    from ykt.store import Store

    cfg = settings.load(ROOT / "config.yaml")
    cfg._data["browser"]["user_data_dir"] = str(ROOT / ".selftest-profile")
    cfg._data["browser"]["start_url"] = "about:blank"
    cfg._data["browser"]["login_grace_seconds"] = 1
    cfg._data["llm"]["base_url"] = f"http://127.0.0.1:{LLM_PORT}/v1"
    cfg._data["llm"]["api_key"] = "sk-selftest"
    cfg._data["llm"]["model"] = "mock-vision"
    cfg._data["notify"]["enabled"] = False
    cfg._data["storage"]["runs_dir"] = "./_selftest-runs"
    cfg._data["storage"]["db_path"] = "./_selftest-runs/t.db"

    runs = ROOT / "_selftest-runs"
    store = Store(runs / "t.db", runs)
    notifier = Notifier(cfg, log)
    pipe = Pipeline(cfg, log, store, notifier)

    br = Browser(cfg, log)
    await br.start()
    ok = True
    try:
        page = br.page
        await page.set_content(HTML, wait_until="load")
        await asyncio.sleep(0.5)
        log.info("假课堂页已就绪，图片 src=%s", await page.get_attribute("#qimg", "src"))

        sol = await pipe.handle(page=page, selector=".exercise img",
                                src=f"http://127.0.0.1:{ASSET_PORT}/q.png", dry_run=False)
        log.info("模型结论: %s", sol.brief())
        await asyncio.sleep(0.5)

        picked = await page.evaluate("() => window.__picked")
        submitted = await page.evaluate("() => !!window.__submitted")
        log.info("页面状态: picked=%s submitted=%s", picked, submitted)
        assert picked == "1", f"应选中第 2 个(B)，实际 {picked}"
        assert submitted is True, "提交按钮未被点击"

        rows = store.recent(5)
        log.info("数据库记录: %s", rows)
        assert rows and rows[0][2] in ("submitted", "clicked_only"), "状态记录不对"

        meta = list((runs).glob("*/meta.json"))
        assert meta, "没有写 meta.json"
        m = json.loads(meta[-1].read_text(encoding="utf-8"))
        assert m["solution"]["answer_letters"] == ["B"], m["solution"]["answer_letters"]
        assert m["picked_indexes"] == [1], m["picked_indexes"]
        log.info("meta.json 校验通过: status=%s picked=%s", m["status"], m["picked_indexes"])
        log.info("=== 端到端自检全部通过 ===")
    except AssertionError as e:
        ok = False
        log.error("自检失败: %s", e)
    finally:
        await br.close()
        store.close()
        a.shutdown()
        l.shutdown()
        import shutil

        shutil.rmtree(ROOT / ".selftest-profile", ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
