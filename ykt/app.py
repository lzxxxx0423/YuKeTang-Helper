"""把监听跑在后台线程里，并对外暴露启动/停止/校准/试识别/页面诊断。"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import settings as settings_mod
from .notify import Notifier
from .pipeline import Pipeline
from .state import State
from .store import Store

ROOT = Path(__file__).resolve().parent.parent


class App:
    def __init__(self, cfg_path: str = "config.yaml", mock: bool | None = None):
        self.cfg = settings_mod.load(
            ROOT / cfg_path if not Path(cfg_path).is_absolute() else cfg_path
        )
        if mock is not None:
            self.cfg.data.setdefault("llm", {})["mock"] = bool(mock)
        self.state = State()
        self.root = ROOT
        self._thread: threading.Thread | None = None
        self._stop: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.browser = None
        self.watcher = None
        self._mock_srv = None
        self._apply_mock()
        self.store = self._make_store()
        self.notifier = Notifier(self.cfg, self._logger())
        self.pipeline = Pipeline(self.cfg, self._logger(), self.store, self.notifier)

    # ---------- 基础设施 ----------
    def _apply_mock(self) -> None:
        """llm.mock: true → 起本地假模型，并把 base_url 指过去。"""
        if not self.cfg.get("llm.mock", False):
            return
        from . import mockllm

        self._mock_srv, url = mockllm.start(
            int(self.cfg.get("llm.mock_port", mockllm.DEFAULT_PORT))
        )
        self.cfg.data["llm"]["base_url"] = url
        self.cfg.data["llm"]["api_key"] = "sk-mock"
        self.cfg.data["llm"]["model"] = "mock-vision"
        self.state.log(
            "WARNING", f"演示模式已开启：使用本地假模型 {url}（答案不可信，只用于验证流程）"
        )

    def _logger(self) -> logging.Logger:
        return logging.getLogger("ykt")

    def _make_store(self) -> Store:
        return Store(
            self.cfg.path_of("storage.db_path", "./data/answers.db"),
            self.cfg.path_of("storage.runs_dir", "./runs"),
            self.cfg.path_of("storage.error_log_path", "./data/failures.log"),
        )

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ---------- 上次课堂页记忆 ----------
    @property
    def _last_page_file(self) -> Path:
        return ROOT / "last_page.json"

    def remember_page(self, url: str) -> None:
        """只记雨课堂课堂页（/lesson/fullscreen/v3/<lesson>/...），同节课内保留 ppt 放映位置。"""
        try:
            m = re.search(r"/lesson/fullscreen/v3/(\d+)", url or "")
            if not m:
                return
            lesson_id = m.group(1)
            old: dict[str, Any] = {}
            try:
                old = json.loads(self._last_page_file.read_text(encoding="utf-8"))
            except Exception:
                old = {}
            same = old.get("lesson_id") == lesson_id
            ppt = re.search(r"/ppt/(\d+)", url)
            exercise = re.search(r"/exercise/(\d+)", url)
            data = {
                "url": url,
                "lesson_id": lesson_id,
                "ppt_index": ppt.group(1) if ppt else (old.get("ppt_index") if same else None),
                "exercise_index": exercise.group(1) if exercise else None,
                "ts": datetime.now().isoformat(timespec="seconds"),
            }
            self._last_page_file.write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except Exception:
            pass

    def load_last_page(self) -> dict[str, Any] | None:
        try:
            d = json.loads(self._last_page_file.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(d, dict) or not d.get("lesson_id"):
            return None
        # 严格校验：子串匹配会被 "https://evil.com/?x=yuketang.cn" 绕过，
        # 启动时就会把受信浏览器导航到攻击者页面。
        try:
            from urllib.parse import urlparse

            u = urlparse(str(d.get("url", "")))
            host = (u.hostname or "").lower()
            if u.scheme != "https" or not (
                host == "yuketang.cn" or host.endswith(".yuketang.cn")
            ):
                return None
        except Exception:
            return None
        return d

    @staticmethod
    def page_url_from_record(d: dict[str, Any]) -> str:
        base = f"https://changjiang.yuketang.cn/lesson/fullscreen/v3/{d['lesson_id']}"
        if d.get("ppt_index"):
            return f"{base}/ppt/{d['ppt_index']}"
        return str(d.get("url") or base)

    async def _try_enter_active_lesson(self, page) -> bool:
        """首页如果有「正在上课」横幅就点进去（新的课 lesson_id 会变，横幅入口是稳定的）。"""
        try:
            el = page.locator(".jump_lesson__bar").first
            if not (await el.count()) or not (await el.is_visible()):
                return False
            before = {id(p) for p in page.context.pages}
            await el.click()
            for _ in range(12):
                await asyncio.sleep(1)
                fresh = [p for p in page.context.pages if id(p) not in before and not p.is_closed()]
                if fresh:
                    self.browser.page = fresh[-1]
                    try:
                        await self.browser.page.bring_to_front()
                    except Exception:
                        pass
                    self._logger().info("自动进入课堂: %s", self.browser.page.url)
                    return True
                if "/lesson/" in (page.url or ""):
                    self._logger().info("自动进入课堂（同页跳转）: %s", page.url)
                    return True
            self._logger().warning("点了「正在上课」但没有进入课堂")
        except Exception as e:
            self._logger().debug("自动进入课堂失败: %s", e)
        return False

    # ---------- 生命周期 ----------
    def start_watch(self) -> dict[str, Any]:
        if self.running:
            return {"ok": False, "msg": "已经在运行"}
        self.state.set(
            mode="watching",
            stage="正在启动浏览器…",
            error="",
            started_at=datetime.now().strftime("%H:%M:%S"),
        )
        self._thread = threading.Thread(
            target=self._thread_main, daemon=True, name="ykt-watch"
        )
        self._thread.start()
        return {"ok": True, "msg": "已启动"}

    def stop_watch(self) -> dict[str, Any]:
        if not self.running:
            return {"ok": False, "msg": "当前没有在监听"}
        self.state.set(stage="正在停止…")
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        return {"ok": True, "msg": "已发出停止信号"}

    def set_browser_window(self, state: str = "minimized") -> dict[str, Any]:
        """把监听用的浏览器窗口最小化 / 还原（面板上的按钮）。"""
        if not self.running or not self._loop or not self.browser:
            return {"ok": False, "msg": "当前没有在监听"}
        if state not in ("minimized", "normal"):
            return {"ok": False, "msg": f"不支持的状态: {state}"}
        try:
            fut = asyncio.run_coroutine_threadsafe(
                self.browser.set_window_state(state), self._loop
            )
            ok = fut.result(timeout=10)
            return {
                "ok": bool(ok),
                "msg": "窗口已最小化" if state == "minimized" else "窗口已还原",
            }
        except Exception as e:
            return {"ok": False, "msg": f"操作失败: {e}"}

    # ---------- 诊断 ----------
    def inspect_page(self) -> dict[str, Any]:
        """诊断当前页面：URL、图片清单、各候选选择器命中数。用来定选择器。"""
        if not self.running or not self._loop or not self.browser:
            return {"ok": False, "msg": "未在监听"}
        try:
            fut = asyncio.run_coroutine_threadsafe(self._inspect(), self._loop)
            return fut.result(timeout=20)
        except Exception as e:
            return {"ok": False, "msg": f"诊断失败: {e}"}

    async def _inspect(self) -> dict[str, Any]:
        page = self.browser.page
        out: dict[str, Any] = {"ok": True}
        try:
            out["url"] = page.url
        except Exception:
            out["url"] = "?"
        try:
            out["title"] = await page.title()
        except Exception:
            out["title"] = "?"
        try:
            out["total_imgs"] = await page.evaluate(
                "() => document.querySelectorAll('img').length"
            )
            out["images"] = await page.evaluate(
                """() => Array.from(document.querySelectorAll('img')).slice(0, 40).map(e => ({
                    src: (e.currentSrc || e.src || '').slice(0, 140),
                    w: e.naturalWidth, h: e.naturalHeight,
                    cls: (e.className || '').toString().slice(0, 60),
                    parent: (e.parentElement && (e.parentElement.className || '')).toString().slice(0, 60)
                }))"""
            )
        except Exception as e:
            out["images"] = []
            out["img_error"] = str(e)

        async def count_all(key: str, sels) -> dict[str, int]:
            res: dict[str, int] = {}
            for sel in (sels or []):
                try:
                    res[sel] = await page.locator(sel).count()
                except Exception:
                    res[sel] = -1
            out[key] = res
            return res

        await count_all("image_selectors", self.cfg.get("watch.image_container_selectors"))
        await count_all("option_selectors", self.cfg.get("options.selectors"))
        await count_all("submit_selectors", self.cfg.get("options.submit_selectors"))
        try:
            out["class_stats"] = await page.evaluate(
                """() => {
                    const cnt = {};
                    const re = /option|choice|answer|quest|exercise|problem|optionItem|answerItem|radio|checkbox/i;
                    document.querySelectorAll('*').forEach(e => {
                        const c = (e.className || '').toString().trim();
                        if (!c) return;
                        c.split(/\\s+/).forEach(x => { if (re.test(x)) cnt[x] = (cnt[x] || 0) + 1; });
                    });
                    return Object.entries(cnt).sort((a, b) => b[1] - a[1]).slice(0, 40);
                }"""
            )
        except Exception as e:
            out["class_stats"] = []
            out["class_error"] = str(e)
        return out

    def list_pages(self) -> dict[str, Any]:
        """列出所有标签页。雨课堂点课程会新开标签，题目可能不在第一个页。"""
        if not self.running or not self._loop or not self.browser:
            return {"ok": False, "msg": "未在监听"}
        try:
            fut = asyncio.run_coroutine_threadsafe(self._pages(), self._loop)
            return fut.result(timeout=20)
        except Exception as e:
            return {"ok": False, "msg": f"列页面失败: {e}"}

    async def _pages(self) -> dict[str, Any]:
        ctx = self.browser.context
        out = []
        for i, p in enumerate(ctx.pages):
            try:
                out.append({"i": i, "url": p.url, "title": await p.title()})
            except Exception:
                out.append({"i": i, "url": "?", "title": "?"})
        cur = -1
        try:
            cur = ctx.pages.index(self.browser.page)
        except ValueError:
            pass
        return {"ok": True, "count": len(out), "current": cur, "pages": out}

    def switch_page(self, index: int) -> dict[str, Any]:
        """把监听焦点切到指定标签页。"""
        if not self.running or not self._loop or not self.browser:
            return {"ok": False, "msg": "未在监听"}
        try:
            fut = asyncio.run_coroutine_threadsafe(self._switch(index), self._loop)
            return fut.result(timeout=20)
        except Exception as e:
            return {"ok": False, "msg": f"切换失败: {e}"}

    async def _switch(self, index: int) -> dict[str, Any]:
        ctx = self.browser.context
        pages = list(ctx.pages)
        if index < 0 or index >= len(pages):
            return {"ok": False, "msg": f"index 越界，共 {len(pages)} 个标签"}
        page = pages[index]
        self.browser.page = page
        try:
            await page.bring_to_front()
        except Exception:
            pass
        self._logger().info("监听焦点切到标签 %d: %s", index, page.url)
        return {"ok": True, "url": page.url, "title": await page.title()}

    def eval_js(self, js: str) -> dict[str, Any]:
        if not self.running or not self._loop or not self.browser:
            return {"ok": False, "msg": "未在监听"}
        if not js or len(js) > 20000:
            return {"ok": False, "msg": "js 为空或过长"}
        try:
            fut = asyncio.run_coroutine_threadsafe(self.browser.page.evaluate(js), self._loop)
            return {"ok": True, "result": fut.result(timeout=30)}
        except Exception as e:
            return {"ok": False, "msg": f"执行失败: {e}"}

    # ---------- 后台线程 ----------
    def _thread_main(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._stop = asyncio.Event()
        try:
            self._loop.run_until_complete(self._run())
        except Exception as e:
            self._logger().exception("运行失败")
            self.state.set(mode="idle", stage="异常退出", error=str(e))
        finally:
            self.state.set(mode="idle", session_alive=False)
            try:
                self._loop.close()
            except Exception:
                pass

    async def _run(self) -> None:
        from . import browser as browser_mod
        from .watcher import Watcher

        log = self._logger()
        store = self._make_store()
        notifier = Notifier(self.cfg, log)
        pipeline = Pipeline(self.cfg, log, store, notifier)
        pipeline.state = self.state

        br = browser_mod.Browser(self.cfg, log)
        self.browser = br
        await br.start()
        self.state.set(stage="等待登录（浏览器窗口里扫码）…")
        await br.goto_start()

        # 恢复上次的课堂页，省得每次手动点课程
        resumed = False
        if bool(self.cfg.get("browser.resume_last_page", True)):
            rec = self.load_last_page()
            if rec:
                target = self.page_url_from_record(rec)
                try:
                    await br.page.goto(target, wait_until="domcontentloaded", timeout=35000)
                    await asyncio.sleep(1)
                    now = br.page.url or ""
                    if rec.get("lesson_id", "") in now:
                        log.info("已恢复到上次课堂页: %s", now)
                        self.state.set(stage="已回到上次的课堂页")
                        resumed = True
                    else:
                        log.warning("恢复目标被重定向（%s → %s），回首页", target, now)
                except Exception as e:
                    log.warning("恢复课堂页失败(%s)，回首页", e)

        if not resumed:
            await br.goto_start()
            self.state.set(stage="检查是否有正在进行的课堂…")
            if await self._try_enter_active_lesson(br.page):
                self.state.set(stage="已自动进入正在进行的课堂")
                log.info("已自动进入正在进行的课堂")

        await br.wait_login()
        if bool(self.cfg.get("browser.minimize_after_login", True)):
            await br.set_window_state("minimized")
            self.state.set(stage="已登录，监听中（浏览器已缩到任务栏）")
        else:
            self.state.set(stage="已登录，监听中")
        self.state.set(session_alive=True)

        watcher = Watcher(self.cfg, log, pipeline)
        watcher.state = self.state
        self.watcher = watcher
        await watcher.install_init_script(br.context)
        await watcher.inject(br.page)

        async def keepalive() -> None:
            while not self._stop.is_set():
                await asyncio.sleep(10)
                if self._stop.is_set():
                    return
                try:
                    await br.check_session()
                    self.state.set(session_alive=True)
                except browser_mod.SessionDead as e:
                    log.error("%s", e)
                    msg = str(e)
                    if "浏览器" in msg:
                        self.state.set(session_alive=False, stage="浏览器已关闭，程序已停止")
                        notifier.send(
                            "session_dead", "浏览器被关闭 · 已停止",
                            [msg,
                             "重新运行「启动.bat」即可",
                             "启动后会自动回到上次的课堂页"],
                        )
                    else:
                        self.state.set(session_alive=False, stage="登录态失效，程序已停止")
                        notifier.send(
                            "session_dead", "登录态失效 · 已停止",
                            [msg, "请在浏览器窗口里重新扫码后重启程序"],
                        )
                    self._stop.set()
                    return

        async def dom_snapshot() -> None:
            """页面结构变化就存一份快照：选择器没命中时也有据可查。所有标签都扫。"""
            d = ROOT / "debug"
            d.mkdir(exist_ok=True)
            last: dict[str, tuple] = {}
            while not self._stop.is_set():
                await asyncio.sleep(15)
                if self._stop.is_set():
                    return
                try:
                    ctx = br.context
                    pages = [p for p in ctx.pages if not p.is_closed()]
                except Exception:
                    pages = []
                for idx, page in enumerate(pages):
                    try:
                        # 快照只存雨课堂页面：body.innerText 是页面全文，
                        # 不限制域名会把用户其他标签的内容写进 debug/
                        if not watcher._page_allowed(page):
                            continue
                        snap = await page.evaluate(
                            """() => ({
                                url: location.href,
                                title: document.title,
                                imgs: Array.from(document.querySelectorAll('img')).map(e => ({
                                    src: (e.currentSrc || e.src || '').slice(0, 150),
                                    w: e.naturalWidth, h: e.naturalHeight,
                                    cls: (e.className || '').toString().slice(0, 50),
                                    parent: (e.parentElement && (e.parentElement.className || '')).toString().slice(0, 50)
                                })).filter(x => x.src),
                                cls: (() => {
                                    const c = {};
                                    const re = /option|choice|answer|quest|exercise|problem|radio|checkbox/i;
                                    document.querySelectorAll('*').forEach(e => {
                                        const k = (e.className || '').toString().trim();
                                        if (!k) return;
                                        k.split(/\\s+/).forEach(x => { if (re.test(x)) c[x] = (c[x] || 0) + 1; });
                                    });
                                    return Object.entries(c).sort((a, b) => b[1] - a[1]).slice(0, 30);
                                })(),
                                text: (document.body.innerText || '').slice(0, 1200)
                            })"""
                        )
                        # 记住当前课堂页，下次启动自动回到这里
                        self.remember_page(str(snap.get("url") or ""))
                        key = (
                            snap.get("url"),
                            len(snap.get("imgs") or []),
                            len(snap.get("cls") or []),
                        )
                        tag = f"{idx}:{key}"
                        if last.get(str(idx)) == tag:
                            continue
                        last[str(idx)] = tag
                        f = d / f"dom-{time.strftime('%Y%m%d-%H%M%S')}-t{idx}.json"
                        f.write_text(
                            json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8"
                        )
                        log.info(
                            "DOM 快照: %s (标签%d, 图片 %d 张, 题相关class %d 个)",
                            f.name, idx,
                            len(snap.get("imgs") or []),
                            len(snap.get("cls") or []),
                        )
                    except Exception:
                        continue

        await asyncio.gather(
            watcher.run_loop(br.page, self._stop, page_provider=lambda: br.page),
            keepalive(),
            dom_snapshot(),
            return_exceptions=True,
        )
        await br.close()
        store.close()
        self.state.set(stage="已停止")

    # ---------- 模型设置 ----------
    def save_llm_settings(self, provider: str, base_url: str, api_key: str,
                          model: str, fallback_mode: str) -> dict[str, Any]:
        """面板保存模型设置。会校验多模态：已知纯文本模型直接拒绝。"""
        from .models import classify_model

        kind, why = classify_model(model)
        if kind == "text":
            return {"ok": False,
                    "msg": f"「{model}」是纯文本模型，不能读题图，请换多模态模型（{why}）"}
        # base_url 强制 https（localhost 例外）：http 端点会让
        # Authorization: Bearer <key> 明文过网，中间人可窃 key、改响应
        from urllib.parse import urlparse

        host = (urlparse(base_url).hostname or "").lower()
        if base_url.startswith("http://") and host not in ("127.0.0.1", "localhost"):
            return {"ok": False,
                    "msg": "端点必须用 https://（http 会明文泄露 API key；仅本机调试地址例外）"}
        if fallback_mode not in ("auto", "manual"):
            return {"ok": False, "msg": f"fallback_mode 只能是 auto/manual，收到: {fallback_mode}"}
        try:
            self.cfg.save_llm_settings(provider, base_url, api_key, model, fallback_mode)
        except Exception as e:
            return {"ok": False, "msg": f"写入 config.yaml 失败: {e}"}
        msg = "已保存到 config.yaml"
        if self.running:
            msg += "（监听正在用旧配置，重启监听后生效）"
        if kind == "unknown":
            msg += f"。提示：{why}"
        self.state.log("INFO", f"模型设置已更新: provider={provider} model={model} "
                               f"fallback={fallback_mode} key={'已更新' if api_key else '未改动'}")
        return {"ok": True, "msg": msg}

    def check_model(self, base_url: str = "", api_key: str = "",
                    model: str = "") -> dict[str, Any]:
        """多模态在线校验：静态分类 + 发小测试图验证端点收不收图片。"""
        from .models import classify_model, test_vision_support

        base_url = base_url or str(self.cfg.get("llm.base_url", ""))
        api_key = api_key or str(self.cfg.get("llm.api_key", ""))
        model = model or str(self.cfg.get("llm.model", ""))
        kind, why = classify_model(model)
        out: dict[str, Any] = {"classification": kind, "classification_msg": why}
        if kind == "text":
            out.update(ok=False, msg=f"「{model}」是纯文本模型，不能读图（{why}）")
            return out
        if not base_url or not api_key or not model:
            out.update(ok=False, msg="base_url / api_key / model 有空项，无法在线校验")
            return out
        try:
            ok, msg = asyncio.run(test_vision_support(base_url, api_key, model))
        except Exception as e:
            out.update(ok=False, msg=f"在线校验失败: {e}")
            return out
        out.update(ok=bool(ok), msg=msg)
        return out

    def llm_settings_view(self) -> dict[str, Any]:
        """面板显示用的当前模型设置（key 只给掩码）。"""
        key = str(self.cfg.get("llm.api_key", "") or "")
        masked = (key[:6] + "..." + key[-4:]) if len(key) > 12 else ("***" if key else "")
        return {
            "provider": str(self.cfg.get("llm.provider", "custom")),
            "base_url": str(self.cfg.get("llm.base_url", "")),
            "model": str(self.cfg.get("llm.model", "")),
            "api_key_masked": masked,
            "has_key": bool(key),
            "fallback_mode": str(self.cfg.get("decision.fallback_mode", "auto")),
        }

    # ---------- 校准 ----------
    def calibrate(self) -> dict[str, Any]:
        if self.running:
            return {"ok": False, "msg": "监听中不能校准，先停一下"}
        self.state.set(mode="calibrating", stage="校准：正在开窗…")
        self._thread = threading.Thread(
            target=self._calibrate_main, daemon=True, name="ykt-calibrate"
        )
        self._thread.start()
        return {"ok": True, "msg": "校准已开始（看浏览器窗口）"}

    def _calibrate_main(self) -> None:
        try:
            asyncio.run(self._calibrate())
        except Exception as e:
            self._logger().exception("校准失败")
            self.state.set(mode="idle", stage="校准失败", error=str(e))

    async def _calibrate(self) -> None:
        from . import browser as browser_mod
        from .grabber import collect_sources
        from .submitter import Submitter

        log = self._logger()
        br = browser_mod.Browser(self.cfg, log)
        await br.start()
        try:
            await br.goto_start()
            await br.wait_login()
            self.state.set(stage="校准：请在浏览器里点到一节课的随堂题页面")
            sub = Submitter(self.cfg, log)
            for _ in range(120):
                await asyncio.sleep(3)
                sel, srcs = await collect_sources(
                    br.page, self.cfg.get("watch.image_container_selectors")
                )
                osel, n = await sub.locate_options(br.page)
                self.state.set(
                    stage=f"校准中：图片 {len(srcs)} 张 / 选项 {n} 个 — 请点到随堂题页面"
                )
                if srcs and n > 0:
                    result = {
                        "image_selector": sel,
                        "image_count": len(srcs),
                        "option_selector": osel,
                        "option_count": n,
                        "verdict": (
                            "✅ 当前选择器可用，不需要改"
                            if n >= 2
                            else "⚠ 选项数偏少，可能选择器不够精确"
                        ),
                    }
                    self.state.set(stage="校准完成", calibration=result)
                    log.info("校准结果: %s", result)
                    (ROOT / "calibration.json").write_text(
                        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                    return
            self.state.set(
                stage="校准超时：没检测到题目页",
                error="6 分钟内未命中，请确认页面已停在随堂题上",
            )
        finally:
            await br.close()
            self.state.set(mode="idle")

    # ---------- 试识别（不碰页面） ----------
    def try_image(self, path: Path) -> dict[str, Any]:
        try:
            return asyncio.run(self._try_image(Path(path)))
        except Exception as e:
            return {"ok": False, "msg": f"识别失败: {e}"}

    async def _try_image(self, path: Path) -> dict[str, Any]:
        log = self._logger()
        store = self._make_store()
        pipeline = Pipeline(self.cfg, log, store, Notifier(self.cfg, log))
        sol = await pipeline.handle(image_path=path, dry_run=True)
        store.close()
        return {
            "ok": bool(sol.parsed_ok),
            "question": sol.question,
            "options": sol.options,
            "answer": sol.answer_letters,
            "picked": sol.picked_indexes,
            "confidence": sol.confidence,
            "reason": sol.reason,
            "failure_reason": sol.failure_reason,
            "failure_category": sol.failure_category,
            "failure_detail": sol.failure_detail,
            "type": sol.type,
            "error": sol.error,
        }
