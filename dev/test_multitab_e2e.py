"""多标签端到端验证：在「新开的标签页」里放一道结构完全一致的题，
验证程序能自己发现 → 抓图 → 识别 → 点选项 → 点提交。

结构照抄真实雨课堂：
  section.page-exercise > section.slide__wrap
    > img.cover / p.options-label.MultipleChoice / div.submit-btn
"""

from __future__ import annotations

import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
from _common import get, post

PORT = int(os.environ.get("YKT_PORT", "47821"))
BASE = f"http://127.0.0.1:{PORT}"
ASSET_PORT = 18995


def make_png() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1280, 960), "white")
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 42)
        fb = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 50)
    except OSError:
        f = fb = ImageFont.load_default()
    d.text((80, 60), "单选题  1分", font=fb, fill="black")
    d.text((80, 200), "设 A、B 为两个随机事件，且 P(A)=0.5，", font=f, fill="black")
    d.text((80, 270), "P(B)=0.4，P(A∪B)=0.7，则 P(AB)=（  ）", font=f, fill="black")
    for i, t in enumerate(["A. 0.1", "B. 0.2", "C. 0.3", "D. 0.5"]):
        d.text((140, 420 + i * 110), t, font=f, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


HTML_TMPL = """<!doctype html><html><head><meta charset="utf-8"><title>模拟习题页</title>
<style>
body{margin:0;font-family:"Microsoft YaHei";background:#f5f5f5}
.page-exercise{padding:20px}
.slide__wrap.box-center{position:relative;width:1227px;height:920px;background:#fff;margin:0 auto}
.cover{width:100%;height:100%;object-fit:contain}
.time-box{position:absolute;left:20px;top:20px;color:#888}
.options-label{position:absolute;width:42px;height:42px;border-radius:50%;
  background:#999;color:#fff;text-align:center;line-height:42px;cursor:pointer;font-size:20px}
.options-label.selected{background:rgb(80,150,245)}
.submit-btn{position:absolute;left:485px;top:860px;width:123px;height:34px;
  background:#4c8dff;color:#fff;text-align:center;line-height:34px;cursor:pointer;border-radius:6px}
#A{left:86px;top:380px}#B{left:86px;top:480px}
#C{left:86px;top:580px}#D{left:86px;top:680px}
</style></head><body>
<section class="page-exercise">
  <section class="slide__wrap box-center">
    <div class="time-box"><div class="timing">作答中</div></div>
    <img class="cover" src="http://127.0.0.1:__PORT__/q.png">
    <p class="slide__shape options-label MultipleChoice" id="A">A</p>
    <p class="slide__shape options-label MultipleChoice" id="B">B</p>
    <p class="slide__shape options-label MultipleChoice" id="C">C</p>
    <p class="slide__shape options-label MultipleChoice" id="D">D</p>
    <div class="slide__shape submit-btn" id="submit">提交答案</div>
  </section>
</section>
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

HTML = HTML_TMPL.replace("__PORT__", str(ASSET_PORT))


class H(BaseHTTPRequestHandler):
    png = b""

    def do_GET(self):
        if self.path.startswith("/q.png"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(self.png)))
            self.end_headers()
            self.wfile.write(self.png)
        else:
            body = HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, *a):
        pass


def ev(js, t=40):
    try:
        r = post("/api/eval", {"js": js}, timeout=t)
    except Exception as e:
        return {"__error__": str(e)}
    return r.get("result") if r.get("ok") else {"__error__": r.get("msg")}


def main() -> int:
    H.png = make_png()
    srv = HTTPServer(("127.0.0.1", ASSET_PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{ASSET_PORT}/"
    print("模拟题页:", url)

    print("\n=== 当前标签 ===")
    t0 = post("/api/pages", timeout=15)
    for p in t0.get("pages", []):
        print(f"  [{p['i']}] {p['url'][:90]}")
    cur = t0.get("current")

    print("\n=== 在新标签打开模拟题页（保持当前焦点不变）===")
    js = "((u) => { const w = window.open(u, '_blank'); return w ? 'opened' : 'blocked'; })(" + json.dumps(url) + ")"
    print(" ", ev(js))

    ok = False
    for i in range(20):
        time.sleep(3)
        st = get("/api/status", timeout=10)
        sn = st["snapshot"]
        print(f"  {(i + 1) * 3:>2}s det={sn['stats']['detected']} proc={sn['stats']['processed']} "
              f"skip={sn['stats']['skipped']} tick={sn['stats']['tick']}")
        for l in st["logs"][-3:]:
            msg = l["msg"][:105]
            if any(k in msg for k in ("检测到", "模型", "status=", "提交按钮", "点")):
                print("      >", l["ts"], msg)
        if sn["stats"]["detected"] > 0:
            ok = True
        hist = sn.get("history") or []
        if hist and hist[0].get("status") in ("submitted", "clicked_only"):
            print("\n--- 答题记录 ---")
            print(json.dumps(hist[0], ensure_ascii=False, indent=1))
            h = hist[0]
            print(f"\nstatus={h['status']} answer={h['answer']} conf={h['confidence']}")
            break

    print("\n=== 页面最终状态（切到新标签看）===")
    tp = post("/api/pages", timeout=15)
    new_idx = [p["i"] for p in tp.get("pages", []) if str(p["url"]).startswith(f"http://127.0.0.1:{ASSET_PORT}")]
    if new_idx:
        post("/api/switch-page", {"index": new_idx[0]}, timeout=20)
        time.sleep(1)
        print(json.dumps(ev("""() => ({
            picked: window.__picked,
            submitted: !!window.__submitted,
            selected: Array.from(document.querySelectorAll('.options-label.selected')).map(e => e.id),
            timing: (document.querySelector('.timing') || {}).textContent,
            submitVisible: (() => { const b = document.querySelector('.submit-btn');
                const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; })()
        })"""), ensure_ascii=False, indent=1))
    srv.shutdown()
    print("\n结果:", "检测到题 ✅" if ok else "未检测到 ❌")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
