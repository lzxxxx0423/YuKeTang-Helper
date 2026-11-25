"""验证多标签扫描：在一个新标签里打开习题页，看监听能不能自己发现。"""

from __future__ import annotations

import json
import os
import sys
import time

import httpx
from _common import get, post

PORT = int(os.environ.get("YKT_PORT", "47821"))
BASE = f"http://127.0.0.1:{PORT}"
URL = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("YKT_TEST_LESSON_URL", "")
if not URL:
    raise SystemExit("用法: python test_multitab.py <课堂页URL>  （或设环境变量 YKT_TEST_LESSON_URL）")


def ev(js, t=40):
    try:
        r = post("/api/eval", {"js": js}, timeout=t)
    except Exception as e:
        return {"__error__": str(e)}
    return r.get("result") if r.get("ok") else {"__error__": r.get("msg")}


def tabs():
    try:
        return post("/api/pages", timeout=15)
    except Exception as e:
        return {"ok": False, "msg": str(e)}


print("=== 开新标签前 ===")
t0 = tabs()
for p in t0.get("pages", []):
    print(f"  [{p['i']}] {p['url']}")

print("\n=== 在新标签打开习题页（不改当前焦点）===")
js = "((u) => { const w = window.open(u, '_blank'); return w ? 'opened' : 'blocked'; })(" + json.dumps(URL) + ")"
print(ev(js))

for i in range(8):
    time.sleep(3)
    t = tabs()
    print(f"  {(i + 1) * 3:>2}s 标签数={t.get('count')} 当前={t.get('current')}")
    for p in t.get("pages", []):
        print(f"      [{p['i']}] {p['url'][:95]}")
    if (t.get("count") or 0) > 1:
        break

print("\n=== 监听状态 ===")
try:
    st = get("/api/status", timeout=10)
    sn = st["snapshot"]
    print(f"mode={sn['mode']} stage={sn['stage']} det={sn['stats']['detected']} "
          f"proc={sn['stats']['processed']} skip={sn['stats']['skipped']} tick={sn['stats']['tick']}")
    print("--- 最近日志 ---")
    for l in st["logs"][-12:]:
        print(f"  {l['ts']} [{l['level']}] {l['msg'][:110]}")
except Exception as e:
    print("status err:", e)
