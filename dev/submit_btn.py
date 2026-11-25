"""查提交按钮的真实状态：尺寸、位置、display、是否被遮挡、是否在视口内。"""

from __future__ import annotations

import json
import sys

import httpx
from _common import get, post

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 47821
BASE = f"http://127.0.0.1:{PORT}"


def ev(js: str):
    try:
        r = post("/api/eval", {"js": js}, timeout=45)
    except Exception as e:
        return {"__error__": str(e)}
    return r.get("result") if r.get("ok") else {"__error__": r.get("msg")}


print("URL:", ev("() => location.href"))
print()

print("=== 所有可能的提交类元素（不做可见性过滤）===")
print(json.dumps(ev("""() => {
    const out = [];
    document.querySelectorAll('[class*=submit],button,[class*=btn]').forEach(e => {
        const r = e.getBoundingClientRect();
        const cs = getComputedStyle(e);
        out.push({
            cls: (e.className || '').toString().slice(0, 80),
            tag: e.tagName,
            text: (e.innerText || e.value || '').trim().slice(0, 20),
            rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
            display: cs.display, visibility: cs.visibility, opacity: cs.opacity,
            pointer: cs.pointerEvents, zIndex: cs.zIndex
        });
    });
    return out;
}"""), ensure_ascii=False, indent=1)[:4000])

print()
print("=== 视口 / 滚动 ===")
print(json.dumps(ev("""() => ({
    win: [window.innerWidth, window.innerHeight],
    scrollY: window.scrollY,
    docH: document.documentElement.scrollHeight,
    bodyH: document.body.scrollHeight,
    scrollables: Array.from(document.querySelectorAll('*'))
        .filter(e => e.scrollHeight > e.clientHeight + 50 && e.clientHeight > 200)
        .slice(0, 6)
        .map(e => ({cls: (e.className || '').toString().slice(0, 50),
                    ch: e.clientHeight, sh: e.scrollHeight, top: e.scrollTop}))
})"""), ensure_ascii=False, indent=1))

print()
print("=== 元素中心点命中了谁 ===")
print(json.dumps(ev("""() => {
    const b = document.querySelector('.submit-btn');
    if (!b) return 'no submit-btn';
    const r = b.getBoundingClientRect();
    const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
    const hit = (cx > 0 && cy > 0 && cx < innerWidth && cy < innerHeight)
        ? document.elementFromPoint(cx, cy) : null;
    return {
        rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
        center: [Math.round(cx), Math.round(cy)],
        inViewport: cx > 0 && cy > 0 && cx < innerWidth && cy < innerHeight,
        hitTag: hit ? hit.tagName : null,
        hitCls: hit ? (hit.className || '').toString().slice(0, 70) : null,
        isSelfOrChild: hit ? (hit === b || b.contains(hit)) : null
    };
}"""), ensure_ascii=False, indent=1))
