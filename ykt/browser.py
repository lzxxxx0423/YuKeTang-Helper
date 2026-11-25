"""浏览器：持久化上下文 + 人工登录窗口 + 登录态探活。"""

from __future__ import annotations

import asyncio

from .settings import Config

try:  # 缺依赖时给出可执行的提示，而不是堆栈
    from playwright.async_api import async_playwright
except ImportError:  # pragma: no cover
    async_playwright = None


class SessionDead(RuntimeError):
    pass


class Browser:
    def __init__(self, cfg: Config, logger):
        self.cfg = cfg
        self.log = logger
        self._pw = None
        self.context = None
        self.page = None
        self._alive_fail = 0
        self._recover_fail = 0
        self.threshold = int(cfg.get("browser.alive_fail_threshold", 2))
        self.alive_selectors = list(cfg.get("browser.alive_selectors") or [])

    async def start(self) -> "Browser":
        if async_playwright is None:
            raise SystemExit(
                "缺少 playwright。先执行：\n"
                "  pip install -r requirements.txt\n"
                "  python -m playwright install chromium"
            )
        self._pw = await async_playwright().start()
        udd = self.cfg.path_of("browser.user_data_dir", "./.browser-profile")
        udd.mkdir(parents=True, exist_ok=True)
        launch_kwargs = {
            "user_data_dir": str(udd),
            "headless": bool(self.cfg.get("browser.headless", False)),
            "locale": str(self.cfg.get("browser.locale", "zh-CN")),
            "timezone_id": str(self.cfg.get("browser.timezone", "Asia/Shanghai")),
            "viewport": self.cfg.get("browser.viewport") or {"width": 1600, "height": 1000},
            "slow_mo": int(self.cfg.get("browser.slow_mo", 0) or 0),
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        self.context = await self._launch_with_fallback(launch_kwargs)
        self.context.set_default_timeout(15000)
        self.page = (
            self.context.pages[0] if self.context.pages else await self.context.new_page()
        )
        try:  # 把窗口顶到最前面，别让用户满屏幕找登录页
            await self.page.bring_to_front()
        except Exception:
            pass
        self.log.info("浏览器已启动，profile=%s", udd)
        return self

    async def _launch_with_fallback(self, launch_kwargs: dict):
        """自动选用浏览器：优先用户本机已装的 Edge/Chrome，最后才用 Playwright 自带 chromium。

        Windows 几乎必带 Edge，多数用户因此不必再下载 150MB 的 Playwright chromium。
        browser.channel 配了值（msedge/chrome/chromium）时只用它，不做级联。
        """
        channel = str(self.cfg.get("browser.channel", "") or "").strip()
        candidates = [channel] if channel else ["msedge", "chrome", ""]
        last_err: Exception | None = None
        for ch in candidates:
            kw = dict(launch_kwargs)
            if ch:
                kw["channel"] = ch
            try:
                ctx = await self._pw.chromium.launch_persistent_context(**kw)
                self.log.info("使用浏览器: %s",
                              {"msedge": "本机 Edge", "chrome": "本机 Chrome"}.get(
                                  ch, "Playwright 自带 Chromium"))
                return ctx
            except Exception as e:
                last_err = e
                self.log.debug("浏览器通道 %s 不可用: %s", ch or "bundled", str(e)[:150])
        raise SystemExit(
            "没有可用的浏览器。请安装 Edge 或 Chrome（任选一个），\n"
            "或者执行一次：python -m playwright install chromium\n"
            f"最后一次尝试报错: {last_err}"
        )

    async def set_window_state(self, state: str = "minimized") -> bool:
        """minimized / normal / maximized。缩到任务栏后页面照常渲染、照常收推送。"""
        try:
            cdp = await self.context.new_cdp_session(self.page)
            try:
                win = await cdp.send("Browser.getWindowForTarget")
                await cdp.send(
                    "Browser.setWindowBounds",
                    {"windowId": win["windowId"], "bounds": {"windowState": state}},
                )
            finally:
                await cdp.detach()
            self.log.info("浏览器窗口状态 → %s", state)
            return True
        except Exception as e:
            self.log.warning("设置窗口状态失败(%s): %s", state, e)
            return False

    async def goto_start(self) -> None:
        url = str(self.cfg.get("browser.start_url", "https://changjiang.yuketang.cn/"))
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:
            self.log.warning("打开起始页失败: %s（你可以手动在窗口里导航）", e)
        try:
            await self.page.bring_to_front()
        except Exception:
            pass

    async def wait_login(self) -> bool:
        """给人工 90 秒扫码/登录；期间每隔几秒探活一次。"""
        grace = int(self.cfg.get("browser.login_grace_seconds", 90))
        self.log.info(
            "请在浏览器窗口里完成扫码登录，最多等 %d 秒（已登录会自动继续）...", grace
        )
        loop = asyncio.get_event_loop()
        deadline = loop.time() + grace
        while loop.time() < deadline:
            if await self.is_alive(soft=True):
                self.log.info("登录态正常，开始监听。")
                return True
            await asyncio.sleep(3)
        self.log.warning("等待期间未检测到登录态，仍继续启动监听（探活失败会告警）。")
        return False

    async def ensure_page(self):
        """当前标签被关掉时，自动切到一个还活着的标签；全关了就新开一个。
        整个浏览器/context 已被销毁时抛 SessionDead——这种情况没法自救，必须让上层停。"""
        # 1) 现有页还活着，直接用
        try:
            if self.page is not None and not self.page.is_closed():
                return self.page
        except Exception:
            pass

        # 2) 换一个活着的标签
        try:
            pages = [p for p in self.context.pages if not p.is_closed()]
            if pages:
                self.page = pages[0]
                self.log.info("当前标签已关闭，自动切到: %s", pages[0].url)
                self._recover_fail = 0
                return self.page
        except Exception as e:
            if self._is_closed_error(e):
                raise SessionDead("浏览器窗口已被关闭，无法恢复") from e

        # 3) 全关了，新开一个
        try:
            self.page = await self.context.new_page()
            await self.page.goto(
                str(self.cfg.get("browser.start_url", "https://changjiang.yuketang.cn/")),
                wait_until="domcontentloaded", timeout=45000,
            )
            self.log.info("所有标签都关了，已新开一个: %s", self.page.url)
            self._recover_fail = 0
            return self.page
        except Exception as e:
            # 整个浏览器没了：不再无限重试刷屏，直接判定会话结束
            if self._is_closed_error(e):
                raise SessionDead("浏览器窗口已被关闭，无法恢复") from e
            self._recover_fail += 1
            if self._recover_fail >= 3:
                raise SessionDead(f"页面恢复连续失败 {self._recover_fail} 次: {e}") from e
            self.log.warning("无法恢复页面(%d/3): %s", self._recover_fail, e)
            return None

    @staticmethod
    def _is_closed_error(e: Exception) -> bool:
        m = str(e).lower()
        return any(k in m for k in (
            "has been closed", "target closed", "target page",
            "browser has been closed", "context has been closed",
            "connection closed", "browser closed",
        ))

    async def is_alive(self, soft: bool = False) -> bool:
        """任一 alive selector 可见 → 存活。soft=True 时不计数、不抛异常。"""
        if await self.ensure_page() is None:
            return False
        title = ""
        try:
            title = await self.page.title()
        except Exception:
            pass
        if any(k in title for k in ("登录", "login", "Login")):
            ok = False
        else:
            ok = False
            for sel in self.alive_selectors:
                try:
                    loc = self.page.locator(sel)
                    if await loc.count() and await loc.first.is_visible():
                        ok = True
                        break
                except Exception:
                    continue
            # 探活选择器没命中时的兜底：页面仍在雨课堂域名内且标题正常，
            # 才认为可能已登录（防止页面改版导致选择器失效后疯狂误报）。
            # 只凭"标题非空"会把任何正常渲染的页面都当存活，探活形同虚设。
            if not ok and self.alive_selectors and title.strip():
                try:
                    url = self.page.url or ""
                except Exception:
                    url = ""
                if "yuketang.cn" in url:
                    ok = True
        if soft:
            return ok
        self._alive_fail = 0 if ok else self._alive_fail + 1
        return ok

    async def check_session(self) -> None:
        ok = await self.is_alive()
        if not ok and self._alive_fail >= self.threshold:
            raise SessionDead(f"登录态疑似失效（连续 {self._alive_fail} 次探活失败）")
        return None

    async def close(self) -> None:
        try:
            if self.context:
                await self.context.close()
        except Exception:
            pass
        try:
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
