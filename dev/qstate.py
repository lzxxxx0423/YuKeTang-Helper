"""看当前习题页的作答状态：选了哪个、有没有提交按钮、系统怎么认的。"""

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
print("=== 页面文本 ===")
print(ev("() => (document.body.innerText || '').replace(/\\s*\\n\\s*/g, '|').slice(0, 400)"))
print()
print("=== 选项与状态 ===")
print(json.dumps(ev("""() => Array.from(document.querySelectorAll('.options-label')).map((e, i) => ({
    i,
    letter: (e.innerText || '').trim(),
    cls: (e.className || '').toString(),
    selected: /selected|active|checked|current/i.test((e.className || '').toString())
              || (getComputedStyle(e).backgroundColor || '').includes('76, 141, 255')
              || (getComputedStyle(e).backgroundColor || '').includes('64, 128'),
    bg: getComputedStyle(e).backgroundColor
}))"""), ensure_ascii=False, indent=1))
print()
print("=== 提交按钮 ===")
print(json.dumps(ev("""() => {
    const out = [];
    document.querySelectorAll('.submit-btn,[class*=submit]').forEach(e => {
        const r = e.getBoundingClientRect();
        out.push({
            cls: (e.className || '').toString().slice(0, 90),
            text: (e.innerText || '').trim().slice(0, 20),
            visible: r.width > 0 && r.height > 0,
            disabled: !!e.disabled || /disabled|gray|grey/i.test((e.className || '').toString()),
            pointer: getComputedStyle(e).pointerEvents
        });
    });
    return out;
}"""), ensure_ascii=False, indent=1))
print()
print("=== 状态标记 ===")
print(json.dumps(ev("""() => {
    const out = [];
    document.querySelectorAll('.time-box,[class*=timing],.status,[class*=status]').forEach(e => {
        const t = (e.innerText || '').trim();
        if (t && out.length < 10) out.push({cls: (e.className || '').toString().slice(0, 60), text: t.slice(0, 30)});
    });
    return out;
}"""), ensure_ascii=False, indent=1))
