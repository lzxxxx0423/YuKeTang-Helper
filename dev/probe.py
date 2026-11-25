"""现场探查正在监听的雨课堂页面 DOM，用来定选择器。

用法:
    python probe.py                 # 看当前页面概况
    python probe.py <port>          # 指定面板端口
"""

from __future__ import annotations

import json
import sys

import httpx
from _common import get, post

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 47821
BASE = f"http://127.0.0.1:{PORT}"


def ev(js: str):
    r = post("/api/eval", {"js": js}, timeout=40)
    if not r.get("ok"):
        return {"__error__": r.get("msg")}
    return r.get("result")


def show(title: str, data, limit: int = 1400) -> None:
    print(f"\n=== {title} ===")
    s = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)
    print(s[:limit])


def main() -> int:
    st = get("/api/status", timeout=10)["snapshot"]
    print(f"模式={st['mode']}  阶段={st['stage']}")
    if st["mode"] == "idle":
        print("程序没在监听，先启动。")
        return 1

    show("当前 URL / 标题", ev("() => ({url: location.href, title: document.title})"))
    show("页面可见文本(前 500 字)",
         ev("() => (document.body.innerText || '').replace(/\\s*\\n\\s*/g, '\\n').slice(0, 500)"))
    show("图片总数", ev("() => document.querySelectorAll('img').length"))
    show("题相关 class 统计(前 20)",
         ev("""() => {
             const cnt = {};
             const re = /option|choice|answer|quest|exercise|problem|radio|checkbox/i;
             document.querySelectorAll('*').forEach(e => {
                 const c = (e.className || '').toString().trim();
                 if (!c) return;
                 c.split(/\\s+/).forEach(x => { if (re.test(x)) cnt[x] = (cnt[x] || 0) + 1; });
             });
             return Object.entries(cnt).sort((a, b) => b[1] - a[1]).slice(0, 20);
         }"""))
    show("含 'option/choice/answer' 的元素样本", ev("""() => {
        const out = [];
        document.querySelectorAll('[class*=option],[class*=choice],[class*=answer]').forEach(e => {
            if (out.length >= 12) return;
            const r = e.getBoundingClientRect();
            out.push({cls: (e.className || '').toString().slice(0, 60),
                      tag: e.tagName,
                      txt: (e.innerText || '').trim().slice(0, 40),
                      w: Math.round(r.width), h: Math.round(r.height),
                      visible: r.width > 0 && r.height > 0});
        });
        return out;
    }"""), 2000)
    show("最大的图片(候选题干图)", ev("""() => Array.from(document.querySelectorAll('img'))
        .map(e => ({src: (e.currentSrc || e.src || '').slice(0, 120),
                    w: e.naturalWidth, h: e.naturalHeight,
                    cls: (e.className || '').toString().slice(0, 40),
                    parent: (e.parentElement && e.parentElement.className || '').toString().slice(0, 40)}))
        .filter(x => x.w > 200 && x.h > 100)
        .sort((a, b) => (b.w * b.h) - (a.w * a.h))
        .slice(0, 10)"""), 2000)
    show("可选入口(链接/按钮文本)", ev("""() => Array.from(document.querySelectorAll('a[href],button,[class*=btn]'))
        .map(e => ({t: (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 20),
                    h: e.getAttribute && e.getAttribute('href')}))
        .filter(x => x.t).slice(0, 20)"""), 1400)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
