"""验证「PPT 翻页不误触发」：同一页面里换图，但页面没有选项 → 必须跳过。"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ykt import settings
from ykt.watcher import Watcher

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("t")

PPT_PAGE = """<html><body>
<section class="slide__wrap box-center">
  <img class="cover" id="cover" src="https://example.com/slide1.jpg">
</section></body></html>"""

EXERCISE_PAGE = """<html><body>
<section class="page-exercise"><section class="slide__wrap">
  <img class="cover" id="cover" src="https://example.com/q1.jpg">
  <p class="options-label MultipleChoice">A</p>
  <p class="options-label MultipleChoice">B</p>
  <p class="options-label MultipleChoice">C</p>
  <p class="options-label MultipleChoice">D</p>
  <div class="submit-btn">提交答案</div>
</section></section></body></html>"""


class FakePipeline:
    def __init__(self):
        self.calls = []

    async def handle(self, **kw):
        self.calls.append(kw)
        await asyncio.sleep(0.05)


async def main() -> int:
    from playwright.async_api import async_playwright

    cfg = settings.load("config.yaml")
    cfg._data["browser"]["headless"] = True
    pipe = FakePipeline()
    w = Watcher(cfg, log, pipe)

    pw = await async_playwright().start()
    br = await pw.chromium.launch(channel="msedge", headless=True)
    page = await br.new_page()
    ok = True
    try:
        # --- 场景 1：PPT 页，只有图，没有选项 ---
        await page.set_content(PPT_PAGE)
        w._last_srcs_by_page.clear()
        w._seen.clear()
        n1 = await w.scan(page)
        print(f"[PPT 页] 首次扫描命中={n1} (应 0) stats={w.stats}")
        await page.evaluate("() => { document.getElementById('cover').src = "
                            "'https://example.com/slide2.jpg' }")
        await asyncio.sleep(0.2)
        n2 = await w.scan(page)
        print(f"[PPT 页] 翻页后命中={n2} (应 0) skipped={w.stats['skipped']}")
        if n1 != 0 or n2 != 0:
            ok = False
            print("  ✗ PPT 翻页被误判成题")
        else:
            print("  ✓ PPT 翻页已正确跳过，不会调模型")

        # --- 场景 2：真题目页，有 4 个选项 ---
        await page.set_content(EXERCISE_PAGE)
        w._last_srcs_by_page.clear()
        w._seen.clear()
        w._cooldown_until = 0
        n3 = await w.scan(page)
        await asyncio.sleep(0.6)
        print(f"[习题页] 命中={n3} (应 1) 调模型次数={len(pipe.calls)} stats={w.stats}")
        if n3 != 1 or len(pipe.calls) != 1:
            ok = False
            print("  ✗ 真题目没有被处理")
        else:
            print("  ✓ 真题目被正常处理")

        # --- 场景 3：习题页换了一张题图 ---
        w._seen.clear()
        w._last_srcs_by_page.clear()
        w._cooldown_until = 0
        await page.evaluate("() => { document.getElementById('cover').src = "
                            "'https://example.com/q2.jpg' }")
        await asyncio.sleep(0.2)
        n4 = await w.scan(page)
        await asyncio.sleep(0.6)
        print(f"[习题页] 第二题命中={n4} (应 1) 调模型次数={len(pipe.calls)}")
        if n4 != 1:
            ok = False
            print("  ✗ 第二题没被检测到")
        else:
            print("  ✓ 第二题被检测到")

        print("\n结果:", "全部通过 ✅" if ok else "有失败 ❌")
    finally:
        await br.close()
        await pw.stop()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
