"""验证「模型答不出来 → 随机选一个提交」是否真的执行。

做法：假习题页（4 个选项）+ 假 LLM（永远返回空 content），看程序会不会乱点一个并提交。
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

ASSET_PORT = 18996
LLM_PORT = 18997


def make_png() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1280, 960), "white")
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 42)
    except OSError:
        f = ImageFont.load_default()
    d.text((80, 100), "单选题 1分", font=f, fill="black")
    d.text((80, 260), "这是一道故意让模型答不出来的题", font=f, fill="black")
    for i, t in enumerate(["A. 甲", "B. 乙", "C. 丙", "D. 丁"]):
        d.text((140, 420 + i * 110), t, font=f, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


HTML_TMPL = """<!doctype html><html><head><meta charset="utf-8"><title>模拟题</title>
<style>
body{margin:0;font-family:"Microsoft YaHei";background:#f5f5f5}
.page-exercise{padding:20px}
.slide__wrap.box-center{position:relative;width:1227px;height:920px;background:#fff;margin:0 auto}
.cover{width:100%;height:100%;object-fit:contain}
.options-label{position:absolute;width:42px;height:42px;border-radius:50%;
  background:#999;color:#fff;text-align:center;line-height:42px;cursor:pointer}
.options-label.selected{background:rgb(80,150,245)}
.submit-btn{position:absolute;left:485px;top:860px;width:123px;height:34px;
  background:#4c8dff;color:#fff;text-align:center;line-height:34px;cursor:pointer}
#A{left:86px;top:380px}#B{left:86px;top:480px}
#C{left:86px;top:580px}#D{left:86px;top:680px}
</style></head><body>
<section class="page-exercise"><section class="slide__wrap box-center">
  <div class="time-box"><div class="timing">作答中</div></div>
  <img class="cover" src="http://127.0.0.1:__ASSET__/q.png">
  <p class="slide__shape options-label MultipleChoice" id="A">A</p>
  <p class="slide__shape options-label MultipleChoice" id="B">B</p>
  <p class="slide__shape options-label MultipleChoice" id="C">C</p>
  <p class="slide__shape options-label MultipleChoice" id="D">D</p>
  <div class="slide__shape submit-btn" id="submit">提交答案</div>
</section></section>
<script>
document.querySelectorAll('.options-label').forEach(el => el.addEventListener('click', () => {
  document.querySelectorAll('.options-label').forEach(x => x.classList.remove('selected'));
  el.classList.add('selected');
  window.__picked = el.id;
}));
document.getElementById('submit').addEventListener('click', () => {
  window.__submitted = true;
  document.querySelector('.timing').textContent = '已完成';
});
</script></body></html>"""


class AssetH(BaseHTTPRequestHandler):
    png = b""

    def do_GET(self):
        if self.path.startswith("/q.png"):
            body, ctype = self.png, "image/png"
        else:
            body, ctype = (HTML_TMPL.replace("__ASSET__", str(ASSET_PORT)).encode(),
                           "text/html; charset=utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class EmptyLlmH(BaseHTTPRequestHandler):
    """永远返回空 content，模拟模型答不出来。"""

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps({
            "choices": [{"message": {"content": "", "reasoning_content": "思考中…"},
                         "finish_reason": "length"}],
            "usage": {"completion_tokens": 800,
                      "completion_tokens_details": {"reasoning_tokens": 800}},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    log = logging.getLogger("t")

    AssetH.png = make_png()
    a = HTTPServer(("127.0.0.1", ASSET_PORT), AssetH)
    l = HTTPServer(("127.0.0.1", LLM_PORT), EmptyLlmH)
    for s in (a, l):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    time.sleep(0.3)

    from ykt import settings
    from ykt.notify import Notifier
    from ykt.pipeline import Pipeline
    from ykt.store import Store

    cfg = settings.load("config.yaml")
    cfg._data["browser"]["headless"] = True
    cfg._data["llm"]["base_url"] = f"http://127.0.0.1:{LLM_PORT}/v1"
    cfg._data["llm"]["api_key"] = "sk-test"
    cfg._data["llm"]["model"] = "empty-model"
    cfg._data["llm"]["retries"] = 0
    cfg._data["notify"]["enabled"] = False
    cfg._data["notify"]["desktop"] = False
    cfg._data["decision"]["random_on_failure"] = True
    cfg._data["storage"]["runs_dir"] = "./_rand_runs"
    cfg._data["storage"]["db_path"] = "./_rand_runs/t.db"
    print("random_on_failure =", cfg.get("decision.random_on_failure"))

    runs = Path("_rand_runs")
    store = Store(runs / "t.db", runs)
    pipe = Pipeline(cfg, log, store, Notifier(cfg, log))

    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    br = await pw.chromium.launch(channel="msedge", headless=True)
    page = await br.new_page()
    ok = True
    try:
        await page.set_content(HTML_TMPL.replace("__ASSET__", str(ASSET_PORT)), wait_until="load")
        await asyncio.sleep(0.4)
        sol = await pipe.handle(page=page, selector=".page-exercise img.cover",
                               src=f"http://127.0.0.1:{ASSET_PORT}/q.png", dry_run=False)
        print("模型解析成功？", sol.parsed_ok, "| 错误:", sol.error[:70])
        await asyncio.sleep(0.6)
        picked = await page.evaluate("() => window.__picked")
        submitted = await page.evaluate("() => !!window.__submitted")
        sel = await page.evaluate(
            "() => Array.from(document.querySelectorAll('.options-label.selected')).map(e => e.id)")
        timing = await page.evaluate("() => (document.querySelector('.timing')||{}).textContent")
        print(f"页面: picked={picked} submitted={submitted} selected={sel} timing={timing}")
        rows = store.recent(3)
        print("数据库:", rows)
        if submitted and picked in ("A", "B", "C", "D"):
            print(f"\n✓ 模型答不出来时随机选中了 {picked} 并点了提交")
            if rows and "random" in str(rows[0][2]):
                print(f"✓ 状态记录为 {rows[0][2]}")
            else:
                print("⚠ 状态记录没带 random 标记:", rows[0][2] if rows else None)
        else:
            ok = False
            print("\n✗ 没有发生随机作答")
        print("结果:", "通过 ✅" if ok else "失败 ❌")
    finally:
        await br.close()
        await pw.stop()
        store.close()
        a.shutdown()
        l.shutdown()
        import shutil

        shutil.rmtree(runs, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
