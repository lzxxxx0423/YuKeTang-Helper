"""验证「浏览器被关掉」时程序会快速停止并告警，而不是每 10 秒刷一次 WARNING。"""

from __future__ import annotations

import json
import os
import sys
import time

import httpx
from _common import get, post

PORT = int(os.environ.get("YKT_PORT", "47893"))
BASE = f"http://127.0.0.1:{PORT}"


def status():
    return get("/api/status", timeout=10)


def warn_count(logs, keyword="无法恢复页面"):
    return sum(1 for l in logs if keyword in l["msg"])


def main() -> int:
    print("=== 关闭前 ===")
    s = status()
    print(f"  mode={s['snapshot']['mode']} stage={s['snapshot']['stage']}")
    print(f"  已有 '无法恢复页面' 警告: {warn_count(s['logs'])} 条")

    print("\n=== 杀掉浏览器进程（模拟你关掉窗口）===")
    import subprocess

    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
         "Where-Object { $_.CommandLine -like '*browser-profile*' } | "
         "ForEach-Object { Stop-Process -Id $_.ProcessId -Force; $_.ProcessId }"],
        capture_output=True, text=True,
    )
    killed = [x for x in (r.stdout or "").split() if x.strip().isdigit()]
    print(f"  杀掉 {len(killed)} 个 Edge 进程: {killed[:5]}")

    print("\n=== 观察程序反应 ===")
    for i in range(10):
        time.sleep(5)
        try:
            s = status()
        except Exception as e:
            print(f"  {(i + 1) * 5:>2}s 面板已停止响应: {e}")
            break
        sn = s["snapshot"]
        w = warn_count(s["logs"])
        print(f"  {(i + 1) * 5:>2}s mode={sn['mode']:9s} stage={sn['stage'][:28]:28s} "
              f"'无法恢复'警告={w} 条")
        if sn["mode"] == "idle":
            print("\n--- 最终日志 ---")
            for l in s["logs"][-8:]:
                print(f"    {l['ts']} [{l['level']}] {l['msg'][:100]}")
            break

    s = status()
    sn = s["snapshot"]
    w = warn_count(s["logs"])
    ok = sn["mode"] == "idle" and w <= 2
    print(f"\n结果: mode={sn['mode']} 刷屏警告={w} 条")
    print("判定:", "✓ 正确停止且没刷屏" if ok else "✗ 仍在刷屏或没停止")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
