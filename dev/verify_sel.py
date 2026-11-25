"""验证候选选择器在当前习题页的命中情况。"""

from __future__ import annotations

import itertools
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


CAND_IMG = [
    ".page-exercise img.cover",
    ".slide__wrap img.cover",
    ".slide__cmp img.cover",
    ".page-exercise img",
    "img.cover",
    ".exercise img, .question img, .problem img",
]
CAND_OPT = [
    ".page-exercise .options-label",
    ".slide__wrap .options-label",
    ".options-label",
    ".options-label.MultipleChoice",
    ".option-item, .choice-item, .answer-item",
]
CAND_SUB = [
    ".page-exercise .submit-btn",
    ".slide__wrap .submit-btn",
    ".submit-btn",
    "[class*='submit']",
]

js = """(sels) => sels.map(s => {
    let els = [];
    try { els = Array.from(document.querySelectorAll(s)); } catch (e) { return [s, -1]; }
    const vis = els.filter(e => {
        const r = e.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    });
    return [s, els.length, vis.length, vis.slice(0, 6).map(e => (e.innerText || '').trim().slice(0, 12))];
})"""

print("=== 题目图选择器 ===")
for row in ev("(" + js + ")" + "(" + json.dumps(CAND_IMG) + ")") or []:
    print(f"  {str(row[1]):>3} 命中 / {str(row[2]):>3} 可见   {row[0]}")

print("\n=== 选项选择器 ===")
for row in ev("(" + js + ")" + "(" + json.dumps(CAND_OPT) + ")") or []:
    print(f"  {str(row[1]):>3} 命中 / {str(row[2]):>3} 可见   {row[0]}   {row[3] if len(row) > 3 else ''}")

print("\n=== 提交按钮选择器 ===")
for row in ev("(" + js + ")" + "(" + json.dumps(CAND_SUB) + ")") or []:
    print(f"  {str(row[1]):>3} 命中 / {str(row[2]):>3} 可见   {row[0]}   {row[3] if len(row) > 3 else ''}")

print("\n=== 题目图的原图信息 ===")
print(json.dumps(ev("""() => {
    const img = document.querySelector('.page-exercise img.cover');
    if (!img) return 'not found';
    const r = img.getBoundingClientRect();
    return {src: (img.currentSrc || img.src).slice(0, 140),
            natural: img.naturalWidth + 'x' + img.naturalHeight,
            render: Math.round(r.width) + 'x' + Math.round(r.height)};
}"""), ensure_ascii=False, indent=1))

print("\n=== 选项顺序与位置 ===")
print(json.dumps(ev("""() => Array.from(document.querySelectorAll('.page-exercise .options-label'))
    .map((e, i) => {
        const r = e.getBoundingClientRect();
        return {i, t: (e.innerText || '').trim(), x: Math.round(r.x), y: Math.round(r.y),
                cls: (e.className || '').toString().slice(0, 60)};
    })"""), ensure_ascii=False, indent=1))
