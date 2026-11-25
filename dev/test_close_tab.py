"""验证「当前焦点标签被关掉」时程序能否自动恢复，而不是误判登录失效。"""

from __future__ import annotations

import json
import os
import time

import httpx
from _common import get, post

PORT = int(os.environ.get("YKT_PORT", "47870"))
BASE = f"http://127.0.0.1:{PORT}"


def ev(js, t=30):
    r = post("/api/eval", {"js": js}, timeout=t)
    return r.get("result") if r.get("ok") else r


def tabs():
    return post("/api/pages", timeout=15)


def status():
    return get("/api/status", timeout=10)["snapshot"]


print("=== 关闭前 ===")
s = status()
print(f"  mode={s['mode']} tick={s['stats']['tick']}")
print("  标签:", [(p["i"], p["url"][:55]) for p in tabs().get("pages", [])])

print("\n=== 新开一个标签 ===")
print(" ", ev("((u) => { const w = window.open(u, '_blank'); return w ? 'ok' : 'blocked'; })"
              "('https://example.com')"))
time.sleep(4)
tp = tabs()
print("  标签:", [(p["i"], p["url"][:55]) for p in tp.get("pages", [])])

idx = [p["i"] for p in tp.get("pages", []) if "example.com" in str(p["url"])]
print("\n=== 切到新标签并关掉它 ===")
for i in idx:
    post("/api/switch-page", {"index": i}, timeout=20)
    time.sleep(1)
    print("  close tab", i, "->", ev("() => { window.close(); return 'closing'; }"))

for k in range(5):
    time.sleep(4)
    s = status()
    print(f"  {k * 4 + 4:>2}s mode={s['mode']} stage={s['stage'][:40]} tick={s['stats']['tick']}")

print("\n=== 最终 ===")
print("  标签:", [(p["i"], p["url"][:60]) for p in tabs().get("pages", [])])
print("  日志尾部:")
st = get("/api/status", timeout=10)
for l in st["logs"][-8:]:
    print(f"    {l['ts']} [{l['level']}] {l['msg'][:100]}")
