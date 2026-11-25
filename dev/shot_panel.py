"""截面板图，并读 KPI 卡片文字，确认跳过原因细分显示正常。"""

from __future__ import annotations

import asyncio
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 47821


async def main() -> int:
    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    br = await pw.chromium.launch(channel="msedge", headless=True)
    page = await br.new_page(viewport={"width": 1500, "height": 880})
    try:
        await page.goto(f"http://127.0.0.1:{PORT}/", wait_until="load")
        await asyncio.sleep(2.5)
        await page.screenshot(path="panel-skip.png")
        txt = await page.evaluate(
            "() => document.querySelector('#kSkip').closest('.kpi').innerText")
        print("KPI 卡片文字:", repr(txt))
        stat = await page.evaluate(
            """() => ({skip: document.querySelector('#kSkip').textContent,
                       why: document.querySelector('#kSkipWhy').textContent})""")
        print("跳过数:", stat["skip"], "| 细分:", stat["why"])
    finally:
        await br.close()
        await pw.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
