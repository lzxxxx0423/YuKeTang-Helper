"""跳到时间轴上标记「未完成」的那张幻灯片，并把题目 DOM 结构挖出来。"""

from __future__ import annotations

import json
import sys
import time

import httpx
from _common import get, post

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 47821
BASE = f"http://127.0.0.1:{PORT}"


def ev(js: str, timeout: int = 40):
    try:
        r = post("/api/eval", {"js": js}, timeout=timeout)
    except Exception as e:
        return {"__error__": str(e)}
    return r.get("result") if r.get("ok") else {"__error__": r.get("msg")}


def show(title: str, data, limit: int = 2500) -> None:
    print(f"\n=== {title} ===")
    s = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)
    print(s[:limit])


JUMP_JS = """() => {
    const els = Array.from(document.querySelectorAll('.timeline__ppt'));
    if (!els.length) return {ok: false, reason: 'no timeline items'};
    const target = els.find(e => (e.className || '').toString().includes('problem'))
                || els[els.length - 1];
    target.click();
    return {ok: true,
            cls: (target.className || '').toString(),
            text: (target.innerText || '').trim().slice(0, 60)};
}"""

PROBLEM_JS = """() => {
    const out = {options: [], buttons: [], images: [], containers: []};
    const sel = '[class*=option],[class*=choice],[class*=answer],[class*=optionItem]';
    document.querySelectorAll(sel).forEach(e => {
        const r = e.getBoundingClientRect();
        if (r.width < 20 || r.height < 10) return;
        if (out.options.length >= 20) return;
        out.options.push({
            tag: e.tagName,
            cls: (e.className || '').toString().slice(0, 90),
            text: (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80),
            w: Math.round(r.width), h: Math.round(r.height)
        });
    });
    document.querySelectorAll('button,[class*=btn],[class*=submit]').forEach(e => {
        const r = e.getBoundingClientRect();
        const t = (e.innerText || '').trim();
        if (!t || r.width < 10) return;
        if (out.buttons.length >= 15) return;
        out.buttons.push({
            tag: e.tagName,
            cls: (e.className || '').toString().slice(0, 80),
            text: t.replace(/\\s+/g, ' ').slice(0, 40),
            disabled: !!e.disabled || (e.className || '').toString().includes('disabled')
        });
    });
    document.querySelectorAll('img').forEach(e => {
        const r = e.getBoundingClientRect();
        if (r.width < 200 || r.height < 100) return;
        if (out.images.length >= 10) return;
        out.images.push({
            src: (e.currentSrc || e.src || '').slice(0, 110),
            w: Math.round(r.width), h: Math.round(r.height),
            nw: e.naturalWidth, nh: e.naturalHeight,
            cls: (e.className || '').toString().slice(0, 40),
            parent: (e.parentElement && (e.parentElement.className || '')).toString().slice(0, 60)
        });
    });
    return out;
}"""

TEXT_JS = """() => (document.body.innerText || '').replace(/\\s*\\n\\s*/g, '|').slice(0, 900)"""


def main() -> int:
    st = get("/api/status", timeout=10)["snapshot"]
    print(f"模式={st['mode']} 阶段={st['stage']}")

    show("跳转时间轴", ev(JUMP_JS))
    for i in range(6):
        time.sleep(2)
        url = ev("() => location.href")
        print(f"  {(i + 1) * 2}s -> {url}")
        if "ppt/4" in str(url):
            break

    show("页面文本", ev(TEXT_JS), 1200)
    show("题目 DOM 结构", ev(PROBLEM_JS), 4000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
