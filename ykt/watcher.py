"""监听层：MutationObserver 主通道 + 固定轮询兜底 + 去重。"""

from __future__ import annotations

import asyncio
import random
import time

from . import grabber
from .settings import Config

OBSERVER_JS = """
() => {
  if (window.__yktObserverInstalled) return 'already';
  window.__yktObserverInstalled = true;
  window.__yktFire = (reason) => { try { window.__yktNotify && window.__yktNotify(reason); } catch (e) {} };
  try {
    new MutationObserver((muts) => {
      window.__yktLastMut = Date.now();
      window.__yktFire('mut');
    }).observe(document.documentElement, {
      childList: true, subtree: true, attributes: true,
      attributeFilter: ['src', 'class', 'style', 'data-src']
    });
  } catch (e) {}
  return 'installed';
}
"""

# 在文档创建前就装上：跨页面跳转/文档被替换时依然有效
OBSERVER_INIT_SCRIPT = "(" + OBSERVER_JS.strip() + ")();"


class Watcher:
    def __init__(self, cfg: Config, logger, pipeline=None):
        self.cfg = cfg
        self.log = logger
        self.pipeline = pipeline
        self.selectors: list[str] = list(cfg.get("watch.image_container_selectors") or [])
        self.poll_ms = int(cfg.get("watch.poll_interval_ms", 1000))
        self.debounce_ms = int(cfg.get("watch.observer_debounce_ms", 400))
        self.dedupe_ttl = int(cfg.get("watch.dedupe_ttl_seconds", 30))
        self.cooldown = int(cfg.get("watch.cooldown_after_submit_seconds", 5))
        self.scan_existing = bool(cfg.get("watch.scan_existing_on_start", False))
        self.reinject_after = float(cfg.get("watch.reinject_after_seconds", 3))
        self._last_reinject = 0.0

        self._wake = asyncio.Event()
        self._seen: dict[str, float] = {}  # sha/src → 时间戳，做 TTL 去重
        # 每个标签各自的基线。key 用 page 对象本身而不是 id(page)：
        # CPython 会复用已释放对象的 id，新标签可能继承旧标签的基线而漏题。
        self._last_srcs_by_page: dict = {}
        self._last_skip_log: dict = {}  # 同一张图的跳过日志只打一次，防 1 秒轮询刷屏
        self._cooldown_until = 0.0
        self._injected = False
        self._tasks: set = set()  # 保持 create_task 强引用，防止运行中被 GC
        self.stats = {
            "tick": 0, "detected": 0, "processed": 0, "skipped": 0,
            "skip_dedupe": 0,      # 同一张图 30 秒内已经处理过
            "skip_cooldown": 0,    # 刚提交完，冷却中
            "skip_no_options": 0,  # 图变了但页面上没有选项（PPT 翻页）
        }
        self.state = None  # 由 app 注入：ykt.state.State
        self.context = None  # 由 app 注入：用于遍历所有标签
        # 发现图之后先数选项：PPT 翻页也会让 img.src 变，但页面上没有选项按钮。
        # 选项数 < min_options 一律不当作题，避免白烧 token 和误报。
        self.min_options = int(cfg.get("watch.min_options", 2))
        self.option_selectors = list(cfg.get("options.selectors") or [])
        # 只处理这些域名下的页面：扫描器遍历 context 里所有标签，不限制域名时，
        # 任何被打开的恶意页面只要摆两个 .option-item 就能把任意 img.src
        # （含内网地址）塞给抓取器下载并外发给 LLM（SSRF / 数据外发）。
        _ad = cfg.get("watch.allowed_domains")
        # 显式给空列表 = 不限制（自检用）；不给才用默认值
        if _ad is None:
            _ad = ["yuketang.cn"]
        self.allowed_domains = [str(d).lower() for d in _ad]

    def _page_allowed(self, page) -> bool:
        if not self.allowed_domains:
            return True
        try:
            from urllib.parse import urlparse

            host = (urlparse(page.url or "").hostname or "").lower()
        except Exception:
            return False
        return any(host == d or host.endswith("." + d) for d in self.allowed_domains)

    # ---------- 去重 ----------
    @staticmethod
    def _norm_src(src: str) -> str:
        """归一化图片源用于比对：去掉 CDN 签名 query（?e=...&token=...）。

        签名每次重签 URL 就变，直接用完整 src 做基线/去重会导致同一张图
        被当成新题重复处理。下载仍用原始 URL（签名不能丢）。
        """
        if src.startswith(("http://", "https://")) and "?" in src:
            return src.split("?", 1)[0]
        return src

    async def _count_options(self, page) -> int:
        best = 0
        for sel in self.option_selectors:
            try:
                n = await page.locator(sel).count()
            except Exception:
                continue
            if n > best:
                best = n
        return best

    def _is_duplicate(self, key: str) -> bool:
        now = time.time()
        for k, ts in list(self._seen.items()):
            if now - ts > self.dedupe_ttl:
                self._seen.pop(k, None)
        if key in self._seen:
            return True
        self._seen[key] = now
        return False

    # ---------- 注入 ----------
    async def install_init_script(self, context) -> None:
        """在 context 上注册：每次新文档创建时自动装观察器（抗页面跳转）。

        __yktNotify 绑在 context 级而不是 page 级：雨课堂点课程会新开标签，
        page 级绑定只覆盖第一个页，新标签里的观察器唤不醒 Python 侧，
        只能靠轮询兜底。context 级绑定对所有标签（含以后新开的）生效。
        """
        self.context = context
        try:
            await context.expose_binding(
                "__yktNotify", lambda _src, reason=None: self._wake.set()
            )
        except Exception as e:
            self.log.warning("context 级 expose_binding 失败（退回轮询兜底）: %s", e)
        try:
            await context.add_init_script(script=OBSERVER_INIT_SCRIPT)
            self.log.info("已注册 init_script（每次导航自动安装 MutationObserver）")
        except Exception as e:
            self.log.warning("add_init_script 失败: %s", e)

    async def inject(self, page) -> None:
        try:
            r = await page.evaluate(OBSERVER_JS)
            self._injected = True
            self.log.info("MutationObserver 注入结果: %s", r)
        except Exception as e:
            self.log.warning("MutationObserver 注入失败，仅用轮询兜底: %s", e)
            self._injected = False

    # ---------- 单次扫描 ----------
    async def scan(self, page) -> int:
        import time as _t

        self.stats["tick"] += 1
        # 域名白名单：只处理雨课堂页面，其他标签页直接跳过
        if not self._page_allowed(page):
            return 0
        # 自愈：页面跳转/文档被替换会丢观察器
        now = _t.time()
        if now - getattr(self, "_last_reinject", 0) > self.reinject_after:
            self._last_reinject = now
            try:
                r = await page.evaluate(OBSERVER_JS)
                if r == "installed":
                    self.log.debug("观察器已重装（页面可能刚跳转过）")
            except Exception:
                pass
        sel, srcs = await grabber.collect_sources(page, self.selectors)
        last = self._last_srcs_by_page.get(page, [])
        if not srcs:
            self._last_srcs_by_page[page] = []
            return 0

        # 基线/去重都用归一化 src（去签名 query），下载仍用原始 src
        norm = [self._norm_src(s) for s in srcs]
        new_srcs = [s for s, ns in zip(srcs, norm) if ns not in last]
        if self.scan_existing and not last:
            new_srcs = srcs
        if not new_srcs:
            return 0

        src = new_srcs[-1]
        key = self._norm_src(src)
        key = key if len(key) < 500 else key[:200] + ":" + str(len(key))

        # 冷却期内：这张图直接作废并推进基线，避免冷却结束后补答上一题
        if time.time() < self._cooldown_until:
            self._last_srcs_by_page[page] = norm
            self.stats["skipped"] += 1
            self.stats["skip_cooldown"] += 1
            if self._last_skip_log.get(page) != key:
                self._last_skip_log[page] = key
                self.log.info("跳过：刚提交完 %d 秒冷却期内", self.cooldown)
            return 0

        # 硬校验：页面上必须有 >= min_options 个选项才算题。
        # 雨课堂是先换幻灯片图、后渲染选项按钮：若此刻就把图登记进基线，
        # 等选项渲染出来时"图没变"就再也不会判这道题（漏题的根因）。
        # 所以选项不足时**不推进基线**，下一轮扫描同一张图仍会重新数选项。
        opt_n = await self._count_options(page)
        if opt_n < self.min_options:
            self.stats["skipped"] += 1
            self.stats["skip_no_options"] += 1
            if self._last_skip_log.get(page) != key:
                self._last_skip_log[page] = key
                self.log.info("跳过：页面只有 %d 个选项，等选项渲染后再判", opt_n)
            if self.state is not None:
                try:
                    self.state.set(stats=dict(self.stats))
                except Exception:
                    pass
            return 0

        # 通过选项校验才算真正"见过"这张图
        self._last_srcs_by_page[page] = norm
        if self._is_duplicate(key):
            self.stats["skipped"] += 1
            self.stats["skip_dedupe"] += 1
            self.log.info("跳过：这张图 %d 秒内已经处理过（去重）", self.dedupe_ttl)
            return 0

        self.stats["detected"] += 1
        self.log.info("检测到新题图 selector=%s 选项=%d src=%s...", sel, opt_n, src[:90])
        if self.state is not None:
            self.state.set(stage="检测到新题，识别中…")
            self.state.set(stats=dict(self.stats))
        if self.pipeline:
            task = asyncio.create_task(self._run_pipeline(page, sel, src))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return 1

    async def _run_pipeline(self, page, sel: str, src: str) -> None:
        try:
            await self.pipeline.handle(page=page, selector=sel, src=src)
            self.stats["processed"] += 1
        except Exception as e:
            self.log.exception("处理题目时异常: %s", e)
        finally:
            self._cooldown_until = time.time() + self.cooldown

    # ---------- 主循环 ----------
    async def run_loop(self, page, stop: asyncio.Event, page_provider=None) -> None:
        self.log.info("监听开始：轮询 %dms，去重 TTL %ds，冷却 %ds（扫描所有标签页）",
                      self.poll_ms, self.dedupe_ttl, self.cooldown)
        await self._scan_all(page, page_provider)
        while not stop.is_set():
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.poll_ms / 1000)
                await asyncio.sleep(self.debounce_ms / 1000)
            except asyncio.TimeoutError:
                pass
            if stop.is_set():
                break
            try:
                await self._scan_all(page, page_provider)
            except Exception as e:
                self.log.warning("扫描异常: %s", e)
                await asyncio.sleep(1)

    async def _scan_all(self, page, page_provider=None) -> int:
        """遍历所有标签页扫描。雨课堂点课程会新开标签，只盯一个页会漏题。"""
        pages: list = []
        if self.context is not None:
            try:
                pages = [p for p in self.context.pages if not p.is_closed()]
            except Exception:
                pages = []
        if not pages:
            base = page
            if page_provider is not None:
                try:
                    base = page_provider() or page
                except Exception:
                    base = page
            try:
                if base is not None and not base.is_closed():
                    pages = [base]
            except Exception:
                pages = []
        if not pages:
            return 0
        # 清理已关闭标签的基线，防内存缓慢泄漏
        live = set(pages)
        for p in list(self._last_srcs_by_page):
            if p not in live:
                self._last_srcs_by_page.pop(p, None)
        hit = 0
        for p in pages:
            try:
                hit += await self.scan(p)
            except Exception as e:
                self.log.debug("扫描标签失败(%s): %s", getattr(p, "url", "?"), e)
        if self.state is not None:
            try:
                self.state.set(stats=dict(self.stats))
            except Exception:
                pass
        return hit
