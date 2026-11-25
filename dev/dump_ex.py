"""把习题页的 DOM 结构完整倒出来：题干在哪、选项按钮是什么、提交按钮是什么。"""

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


def show(t, d, n=3000):
    print(f"\n=== {t} ===")
    s = d if isinstance(d, str) else json.dumps(d, ensure_ascii=False, indent=1)
    print(s[:n])


print("URL:", ev("() => location.href"))

show("全部大图(>300x200)", ev("""() => Array.from(document.querySelectorAll('img'))
    .map(e => { const r = e.getBoundingClientRect(); return {
        src: (e.currentSrc || e.src || '').slice(0, 110),
        render: Math.round(r.width) + 'x' + Math.round(r.height),
        natural: e.naturalWidth + 'x' + e.naturalHeight,
        cls: (e.className || '').toString().slice(0, 40),
        parent: (e.parentElement && (e.parentElement.className || '')).toString().slice(0, 50)
    }; })
    .filter(x => parseInt(x.natural) > 300)
    .slice(0, 12)"""))

show("canvas 元素", ev("""() => Array.from(document.querySelectorAll('canvas')).map(e => ({
    cls: (e.className || '').toString().slice(0, 50),
    w: e.width, h: e.height }))"""))

show("containers: 含 slide/exercise/answer 且直接子元素多的容器", ev("""() => {
    const out = [];
    document.querySelectorAll('[class*=slide],[class*=exercise],[class*=answer],[class*=question]').forEach(e => {
        const r = e.getBoundingClientRect();
        if (r.width < 300 || r.height < 100) return;
        if (out.length >= 15) return;
        out.push({
            tag: e.tagName,
            cls: (e.className || '').toString().slice(0, 100),
            render: Math.round(r.width) + 'x' + Math.round(r.height),
            children: e.children.length,
            textLen: (e.innerText || '').length,
            text: (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120)
        });
    });
    return out;
}"""))

show("选项 label 的父链", ev("""() => {
    const lab = document.querySelector('.options-label');
    if (!lab) return 'no options-label';
    const chain = [];
    let e = lab;
    for (let i = 0; i < 5 && e; i++) {
        const r = e.getBoundingClientRect();
        chain.push({
            lvl: i, tag: e.tagName,
            cls: (e.className || '').toString().slice(0, 90),
            render: Math.round(r.width) + 'x' + Math.round(r.height),
            children: e.children.length
        });
        e = e.parentElement;
    }
    return chain;
}"""))

show("四个选项 label 各自最近的可点容器", ev("""() => {
    const labels = Array.from(document.querySelectorAll('.options-label'));
    return labels.map((lab, i) => {
        let e = lab.parentElement, picked = null;
        for (let k = 0; k < 4 && e; k++) {
            const r = e.getBoundingClientRect();
            if (r.width > 150 && r.height > 60) { picked = e; break; }
            e = e.parentElement;
        }
        const r = picked ? picked.getBoundingClientRect() : null;
        return {
            i, letter: (lab.innerText || '').trim(),
            container: picked ? (picked.className || '').toString().slice(0, 90) : null,
            render: r ? Math.round(r.width) + 'x' + Math.round(r.height) : null,
            text: picked ? (picked.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 100) : null,
            html: picked ? picked.innerHTML.slice(0, 300) : null
        };
    });
}"""))

show("提交按钮详情", ev("""() => {
    const b = document.querySelector('.submit-btn');
    if (!b) return 'no submit-btn';
    const r = b.getBoundingClientRect();
    return {cls: (b.className || '').toString().slice(0, 120), text: (b.innerText || '').trim(),
            render: Math.round(r.width) + 'x' + Math.round(r.height),
            disabled: !!b.disabled,
            parentCls: (b.parentElement && (b.parentElement.className || '')).toString().slice(0, 80)};
}"""))

show("题目区完整文本(不是 body)", ev("""() => {
    const cands = Array.from(document.querySelectorAll('[class*=slide__shape],[class*=exercise],[class*=answer]'));
    let best = null, bestLen = 0;
    cands.forEach(e => { const t = (e.innerText || '').trim(); if (t.length > bestLen) { bestLen = t.length; best = e; } });
    return best ? {cls: (best.className || '').toString().slice(0, 100), text: (best.innerText || '').slice(0, 500)} : 'none';
}"""))
