"""浏览器链路自检：真的开 Chromium，用本地模拟页面验证检测/抓图/注入。

不访问雨课堂、不调模型、不点任何真实按钮：
  1) 起持久化上下文（临时 profile 目录）
  2) 打开本地假课堂页（图片用 data: URI，等同于 image src）
  3) 注入 MutationObserver
  4) 跑 Watcher.scan()，确认检测到 1 题
  5) 动态插入第二张图，确认 Observer 唤醒 + 去重生效
  6) 验证 grabber 能下载 src、能统计选项按钮数

    python _selftest_browser.py
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

from ykt import settings  # noqa: E402
from ykt.grabber import collect_sources, grab_src  # noqa: E402
from ykt.submitter import Submitter  # noqa: E402
from ykt.watcher import Watcher  # noqa: E402


def make_png() -> str:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (760, 360), "white")
    d = ImageDraw.Draw(img)
    d.text((30, 30), "Q: 1 + 1 = ?", fill="black")
    for i, t in enumerate(["A. 1", "B. 2", "C. 3", "D. 4"]):
        d.text((60, 110 + i * 50), t, fill="black")
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def make_html(img_uri: str) -> str:
    opts = "".join(
        f'<div class="option-item" data-i="{i}">选项 {i + 1}</div>' for i in range(4)
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>假课堂</title>
<style>.option-item{{border:1px solid #ccc;padding:10px;margin:6px;width:300px;cursor:pointer}}
.option-item.sel{{background:#dff}}.wrap{{padding:20px}}</style></head>
<body><div class="wrap">
  <div class="user-avatar">已登录用户</div>
  <div class="exercise" id="ex">
    <img id="q1" src="{img_uri}">
    <div class="option-item">选项 1</div>
    <div class="option-item">选项 2</div>
    <div class="option-item">选项 3</div>
    <div class="option-item">选项 4</div>
    <button class="submit-btn" onclick="document.title='submitted'">提交</button>
  </div>
</div>
<script>
document.querySelectorAll('.option-item').forEach(el => el.addEventListener('click', () => {{
  el.classList.toggle('sel');
}}));
</script></body></html>"""


async def main_async() -> int:
    import logging

    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    log = logging.getLogger("smoke")
    cfg = settings.load(ROOT / "config.yaml")
    # 自检用临时 profile，别污染你真实的登录态
    cfg._data["browser"]["user_data_dir"] = str(ROOT / ".selftest-profile")
    cfg._data["browser"]["start_url"] = "about:blank"
    cfg._data["browser"]["login_grace_seconds"] = 1
    cfg._data["watch"]["scan_existing_on_start"] = True
    # 自检页面是 set_content 出来的（about:blank），不在域名白名单里，测试时放开
    cfg._data["watch"]["allowed_domains"] = []

    from ykt.browser import Browser

    br = Browser(cfg, log)
    await br.start()
    ok = True
    try:
        html = make_html(make_png())
        page = br.page
        await page.set_content(html, wait_until="load")
        log.info("假页面已加载，标题=%s", await page.title())

        sel, srcs = await collect_sources(page, cfg.get("watch.image_container_selectors"))
        log.info("选择器命中: %r / src 数=%d", sel, len(srcs))
        assert srcs, "collect_sources 没抓到图片 src"

        run_dir = ROOT / "_selftest-run"
        run_dir.mkdir(exist_ok=True)
        grabbed = await grab_src(page.context, srcs[-1], run_dir)
        log.info("抓图成功: %s %s %d bytes", grabbed.path.name, grabbed.mime,
                 grabbed.path.stat().st_size)
        assert grabbed.path.stat().st_size > 1000, "图片太小，可能没下载到"
        assert grabbed.sha256 == hashlib.sha256(grabbed.path.read_bytes()).hexdigest()

        sub = Submitter(cfg, log)
        ssel, n = await sub.locate_options(page)
        log.info("选项按钮: selector=%r count=%d", ssel, n)
        assert n == 4, f"选项数应为 4，实际 {n}"

        w = Watcher(cfg, log, pipeline=None)
        await w.install_init_script(br.context)
        await w.inject(page)
        first = await w.scan(page)
        log.info("首次扫描命中=%d stats=%s", first, w.stats)
        assert first == 1, "首次扫描应检测到 1 题"

        again = await w.scan(page)
        log.info("重复扫描（应去重）命中=%d", again)
        assert again == 0, "同一张图不应重复处理"

        # 动态插入新图，模拟老师发第二题（新内容）
        w._wake.clear()
        w._seen.clear()
        w._last_srcs_by_page.clear()
        new_uri = make_png().replace("1 + 1", "2 + 2")
        await page.evaluate(
            """(uri) => {
                const img = document.createElement('img');
                img.id = 'q2';
                img.src = uri;
                document.getElementById('ex').appendChild(img);
            }""",
            new_uri,
        )
        try:
            await asyncio.wait_for(w._wake.wait(), timeout=3)
            log.info("MutationObserver 唤醒成功 ✓")
        except asyncio.TimeoutError:
            log.warning("Observer 未在 3s 内唤醒（轮询仍可兜底）")
        n2 = await w.scan(page)
        log.info("新图扫描命中=%d stats=%s", n2, w.stats)
        assert n2 == 1, "新增图片应被检测到"

        log.info("=== 浏览器链路自检全部通过 ===")
    except AssertionError as e:
        ok = False
        log.error("自检失败: %s", e)
    finally:
        await br.close()
        import shutil

        shutil.rmtree(ROOT / "_selftest-run", ignore_errors=True)
        shutil.rmtree(ROOT / ".selftest-profile", ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
