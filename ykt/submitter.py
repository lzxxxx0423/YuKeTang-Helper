"""回填：按序号点选项按钮 → 点提交。带选项数量硬校验。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from .settings import Config


class OptionMismatch(RuntimeError):
    """页面选项数 != 模型判定的选项数。宁可不交。"""


@dataclass
class SubmitResult:
    ok: bool = False
    picked_indexes: list[int] = field(default_factory=list)
    submited: bool = False
    page_option_count: int = 0
    error: str = ""
    evidence: Path | None = None


class Submitter:
    def __init__(self, cfg: Config, logger):
        self.cfg = cfg
        self.log = logger
        self.selectors: list[str] = list(cfg.get("options.selectors") or [])
        self.submit_selectors: list[str] = list(cfg.get("options.submit_selectors") or [])
        self.order_matches_dom = bool(cfg.get("options.order_matches_dom", True))
        self.order_map = {
            int(k): int(v) for k, v in (cfg.get("options.option_order_map") or {}).items()
        }
        self.settle_ms = int(cfg.get("options.click_settle_ms", 350))

    # ---------- 探测 ----------
    async def locate_options(self, page) -> tuple[str, int]:
        """返回 (命中的selector, 选项按钮数)。取命中数最多的那条链。"""
        best_sel, best_n = "", 0
        for sel in self.selectors:
            try:
                n = await page.locator(sel).count()
            except Exception:
                continue
            if n > best_n:
                best_sel, best_n = sel, n
        return best_sel, best_n

    def map_indexes(self, model_indexes: list[int]) -> list[int]:
        """模型给出的图上序号 → DOM 点击下标。"""
        if self.order_matches_dom or not self.order_map:
            return model_indexes
        one_based = [i + 1 for i in model_indexes]
        return [self.order_map.get(i, i - 1) for i in one_based]

    # ---------- 状态判定 ----------
    @staticmethod
    async def _page_completed(page) -> bool:
        """页面是否已显示「已完成」/「已提交」/「已作答」。"""
        try:
            return bool(await page.evaluate(
                """() => {
                    const sels = ['.time-box', '.timing', '[class*=status]', '[class*=state]'];
                    for (const s of sels) {
                        for (const e of document.querySelectorAll(s)) {
                            const t = (e.innerText || '');
                            if (t.includes('已完成') || t.includes('已提交') || t.includes('已作答'))
                                return true;
                        }
                    }
                    return false;
                }"""
            ))
        except Exception:
            return False

    # ---------- 提交 ----------
    async def submit(
        self,
        page,
        model_indexes: list[int],
        expected_option_count: int,
        run_dir: Path,
        abort_on_mismatch: bool = True,
    ) -> SubmitResult:
        res = SubmitResult()
        sel, n = await self.locate_options(page)
        res.page_option_count = n
        if not sel or n == 0:
            res.error = "页面上找不到选项按钮（选择器链全部未命中）"
            return res
        if expected_option_count and n != expected_option_count:
            msg = f"选项数量不一致: 页面 {n} 个 / 模型判定 {expected_option_count} 个"
            res.error = msg
            if abort_on_mismatch:
                self.log.warning("%s → 放弃提交", msg)
                return res
            self.log.warning("%s → 继续按序号点击（风险高）", msg)

        dom_indexes = self.map_indexes(model_indexes)
        if any(i < 0 or i >= n for i in dom_indexes):
            res.error = f"越界: 要点的下标 {dom_indexes} 超出 0..{n - 1}"
            return res

        loc = page.locator(sel)
        clicked: list[int] = []
        for idx in dom_indexes:
            try:
                el = loc.nth(idx)
                await el.scroll_into_view_if_needed(timeout=3000)
                await el.click(timeout=5000)
                clicked.append(idx)
                await asyncio.sleep(self.settle_ms / 1000)
            except Exception as e:
                res.error = f"点击第 {idx + 1} 个选项失败: {e}"
                res.picked_indexes = clicked
                return res
        res.picked_indexes = clicked
        res.ok = True

        # 提交按钮：雨课堂在「作答中」把按钮显示出来，答完/结束后用内联样式 display:none 藏掉
        clicked_submit = False
        btn_states: list[str] = []
        for ssel in self.submit_selectors:
            try:
                btn = page.locator(ssel).last
                n = await btn.count()
                if not n:
                    btn_states.append(f"{ssel}: 不存在")
                    continue
                vis = await btn.is_visible()
                if not vis:
                    btn_states.append(f"{ssel}: 存在但被隐藏")
                    continue
                await btn.scroll_into_view_if_needed(timeout=3000)
                await btn.click(timeout=5000)
                clicked_submit = True
                res.submited = True
                btn_states.append(f"{ssel}: 已点击")
                await asyncio.sleep(self.settle_ms / 1000)
                break
            except Exception as e:
                btn_states.append(f"{ssel}: 点击失败({e})")
                self.log.warning("提交按钮 %s 点击失败: %s", ssel, e)
        self.log.info("提交按钮状态: %s", " | ".join(btn_states) or "无候选")

        if not clicked_submit:
            done = await self._page_completed(page)
            if done:
                res.submited = True
                self.log.info("提交按钮不可见，但页面已是「已完成」→ 视为已提交")
            else:
                res.error = ("提交按钮不可见且页面未显示已完成: "
                             + (" | ".join(btn_states) or "无候选"))
                self.log.warning("%s → 需要人工确认", res.error)

        try:
            ev = run_dir / "evidence-after-submit.png"
            await page.screenshot(path=str(ev), full_page=False)
            res.evidence = ev
        except Exception:
            pass
        return res
