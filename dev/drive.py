"""驱动正在监听的浏览器：点进课堂、看页面、找题。

用法:
    python drive.py enter        # 点「正在上课」横幅进课堂
    python drive.py info         # 打印当前 URL/标题/文本
    python drive.py img          # 打印所有图片（按面积排序）
    python drive.py cls          # 打印题相关 class 统计
    python drive.py click <sel>  # 点击选择器
"""

from __future__ import annotations

import json
import os
import sys
import time

import httpx
from _common import get, post

PORT = int(os.environ.get("YKT_PORT", "47821"))
BASE = f"http://127.0.0.1:{PORT}"


def ev(js: str):
    r = post("/api/eval", {"js": js}, timeout=40)
    if not r.get("ok"):
        return {"__error__": r.get("msg")}
    return r.get("result")


def j(x, n: int = 1800) -> None:
    print(json.dumps(x, ensure_ascii=False, indent=1)[:n])


def cmd_info() -> None:
    j(ev("() => ({url: location.href, title: document.title, "
         "text: (document.body.innerText||'').replace(/\\s*\\n\\s*/g,'\\n').slice(0,600)})"), 2500)


def cmd_img() -> None:
    j(ev("""() => Array.from(document.querySelectorAll('img'))
        .map(e => ({src: (e.currentSrc||e.src||'').slice(0,110),
                    w: e.naturalWidth, h: e.naturalHeight,
                    cls: (e.className||'').toString().slice(0,40),
                    parent: (e.parentElement && (e.parentElement.className||'')).toString().slice(0,40)}))
        .filter(x => x.w > 0)
        .sort((a,b) => (b.w*b.h)-(a.w*a.h))
        .slice(0, 15)"""), 2500)


def cmd_cls() -> None:
    j(ev("""() => {
        const cnt = {};
        const re = /option|choice|answer|quest|exercise|problem|radio|checkbox|exam|paper|homework/i;
        document.querySelectorAll('*').forEach(e => {
            const c = (e.className||'').toString().trim();
            if (!c) return;
            c.split(/\\s+/).forEach(x => { if (re.test(x)) cnt[x] = (cnt[x]||0)+1; });
        });
        return Object.entries(cnt).sort((a,b)=>b[1]-a[1]).slice(0,30);
    }"""), 1500)


def cmd_enter() -> None:
    js = """() => {
        const el = document.querySelector('.jump_lesson__bar') ||
                   document.querySelector('.onlesson') ||
                   Array.from(document.querySelectorAll('*')).find(e =>
                       (e.className||'').toString().includes('jump_lesson'));
        if (!el) return 'not found';
        el.click();
        return 'clicked: ' + (el.className||'').toString().slice(0,50);
    }"""
    print("click ->", ev(js))
    for i in range(8):
        time.sleep(3)
        info = ev("() => ({url: location.href, title: document.title})")
        print(f"{(i+1)*3:>3}s", info)
        if isinstance(info, dict) and "/v2/web/index" not in str(info.get("url", "")):
            print("\n--- 已离开首页 ---")
            break


def cmd_click(sel: str) -> None:
    js = ("() => { const el = document.querySelector(%s); "
          "if (!el) return 'not found'; el.click(); return 'clicked'; }" % json.dumps(sel))
    print(ev(js))
    time.sleep(3)
    cmd_info()


def cmd_goto(url: str) -> None:
    js = "((u) => { location.href = u; return location.href; })(" + json.dumps(url) + ")"
    print("goto:", ev(js))
    for i in range(8):
        time.sleep(2)
        info = ev("() => ({url: location.href, title: document.title})")
        print(f"{(i+1)*2:>3}s", info)
        if isinstance(info, dict) and info.get("url", "").rstrip("/") == url.rstrip("/"):
            break


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd = sys.argv[1]
    if cmd == "enter":
        cmd_enter()
    elif cmd == "goto" and len(sys.argv) > 2:
        cmd_goto(sys.argv[2])
    elif cmd == "info":
        cmd_info()
    elif cmd == "img":
        cmd_img()
    elif cmd == "cls":
        cmd_cls()
    elif cmd == "click" and len(sys.argv) > 2:
        cmd_click(sys.argv[2])
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
