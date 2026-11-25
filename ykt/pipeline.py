"""处理链：抓图 → 识别 → 决策 → 回填 → 告警 → 留痕。"""

from __future__ import annotations

import random
import time
from pathlib import Path

from . import grabber
from .notify import Notifier
from .settings import Config
from .solver import Solution, Solver
from .store import Store
from .submitter import OptionMismatch, Submitter


class Pipeline:
    def __init__(self, cfg: Config, logger, store: Store, notifier: Notifier):
        self.cfg = cfg
        self.log = logger
        self.store = store
        self.notifier = notifier
        self.solver = Solver(cfg, logger)
        self.submitter = Submitter(cfg, logger)
        self.threshold = float(cfg.get("decision.confidence_threshold", 0.85))
        # auto = 答不出来/低置信按 random_on_failure / submit_low_confidence 自动处理
        # manual = 一律不提交，推送 manual_review 事件给用户人工判断
        self.fallback_mode = str(cfg.get("decision.fallback_mode", "auto")).lower()
        self.state = None  # 由 app 注入：ykt.state.State
        self.last_run_dir = ""  # 最近一次落盘的 run 目录名

    def _push(self, **kw) -> None:
        if self.state is None:
            return
        try:
            self.state.set(**kw)
        except Exception:
            pass

    def _push_history(self, sol: Solution, status: str, picked, latency: int) -> None:
        if self.state is None:
            return
        try:
            self.state.set(last_question={
                "question": sol.question[:200],
                "answer": sol.answer_letters,
                "answer_text": sol.answer_text[:4],
                "confidence": round(sol.confidence, 3),
                "type": sol.type,
                "status": status,
                "picked": picked,
                "latency_ms": latency,
            })
            self.state.push_history({
                "time": time.strftime("%H:%M:%S"),
                "question": (sol.question or "(未识别)")[:80],
                "answer": ",".join(sol.answer_letters) or "-",
                "confidence": round(sol.confidence, 2),
                "status": status,
                "latency_ms": latency,
            })
        except Exception:
            pass

    async def handle(self, *, page=None, selector: str = "", src: str = "",
                     image_path: Path | None = None, dry_run: bool = False):
        t0 = time.time()
        run_dir = self.store.new_run_dir("q")
        self.log.info("→ run_dir=%s", run_dir.name)

        # 1. 抓图：本地文件（回放） > src 原图 > 元素截图
        if image_path is not None:
            raw = Path(image_path).read_bytes()
            import hashlib

            digest = hashlib.sha256(raw).hexdigest()
            dest = run_dir / f"question{Path(image_path).suffix or '.png'}"
            dest.write_bytes(raw)
            grabbed = grabber.Grabbed(
                path=dest, mime=f"image/{(Path(image_path).suffix or '.png').lstrip('.')}",
                source_url=str(image_path), sha256=digest, via="file",
            )
        else:
            try:
                grabbed = await grabber.grab_src(page.context, src, run_dir)
            except Exception as e:
                self.log.warning("src 原图下载失败(%s)，改用元素截图", e)
                grabbed = await grabber.grab_screenshot(page, selector, run_dir)
            await grabber.grab_page_evidence(page, run_dir)

        # 2. 页面选项数（交叉校验 + 给模型的提示）
        if page is not None and not dry_run:
            sel, dom_count = await self.submitter.locate_options(page)
        else:
            sel, dom_count = "", 0
        self.log.info("图片 %s (%d B) / 页面选项 %d 个 via %s",
                      grabbed.path.name, grabbed.path.stat().st_size, dom_count, grabbed.via)

        # 3. 识别
        self._push(stage="模型识别中…")
        sol: Solution = await self.solver.solve(grabbed.path, grabbed.mime, dom_count)

        if not sol.parsed_ok:
            latency = int((time.time() - t0) * 1000)
            # 模型答不出来 → auto 模式按配置随机选；manual 模式交回用户判断
            if (self.fallback_mode == "auto"
                    and bool(self.cfg.get("decision.random_on_failure", True))
                    and not dry_run and dom_count >= 1):
                status, picked = await self._random_submit(page, dom_count, run_dir)
                self._record(run_dir, grabbed, sol, picked=picked, status=status,
                             latency=latency, error=sol.error)
                self._push_history(sol, status, picked, latency)
                self._push(stage="监听中 · 等待下一题")
                return sol
            self._record(run_dir, grabbed, sol, picked=[], status="parse_failed",
                         latency=latency, error=sol.error)
            if self.fallback_mode == "manual":
                self.notifier.send(
                    "manual_review", "模型答不出来 · 请你人工作答",
                    [f"题目图: {grabbed.path.name}", f"原因: {sol.error}",
                     f"页面选项: {dom_count} 个" if dom_count else "页面上没找到选项按钮",
                     "已按 manual 模式跳过自动提交，请手动作答",
                     f"目录: {run_dir}"],
                )
            else:
                self.notifier.send(
                    "error", "识别失败 · 待人工",
                    [f"题目图: {grabbed.path.name}", f"原因: {sol.error}",
                     f"页面选项: {dom_count} 个" if dom_count else "页面上没找到选项按钮",
                     f"目录: {run_dir}"],
                )
            self._push_history(sol, "parse_failed", [], latency)
            self._push(stage="监听中 · 等待下一题")
            return sol

        # 4. 决策
        status, picked, skip_record = await self._decide(
            page, sol, dom_count, run_dir, t0, grabbed, dry_run
        )
        latency = int((time.time() - t0) * 1000)
        if not skip_record:
            self._record(run_dir, grabbed, sol, picked=picked, status=status,
                         latency=latency, error="")
            try:
                run_dir_name = run_dir.name
            except Exception:
                run_dir_name = "?"
            self.last_run_dir = run_dir_name
        else:
            self.log.info("[dry-run] 不写库不落 meta，仅打印")
        self._push_history(sol, status, picked, latency)
        self._push(stage="监听中 · 等待下一题")
        return sol

    async def _random_submit(self, page, option_count: int, run_dir: Path) -> tuple[str, list[int]]:
        """模型没给出答案时，随机挑一个选项交上去，保证不留空。"""
        idx = random.randrange(option_count)
        letter = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
        self.log.warning("模型答不出来 → 随机选题: 第 %d 个（%s），共 %d 个选项",
                         idx + 1, letter, option_count)
        if bool(self.cfg.get("llm.mock", False)):
            # 演示模式防呆：假模型答案不可信，只模拟、绝不点真实页面
            self.notifier.send(
                "submitted", "演示模式 · 模拟随机作答（未点页面）",
                [f"随机目标: {letter}（第 {idx + 1} 个，共 {option_count} 个选项）",
                 f"目录: {run_dir}"],
            )
            return "mock_random", [idx]
        res = await self.submitter.submit(
            page, [idx], option_count, run_dir, abort_on_mismatch=False,
        )
        if res.ok:
            self.notifier.send(
                "random_submitted", "已随机作答（模型没答出来）",
                [f"随机选中: {letter}（第 {idx + 1} 个，共 {option_count} 个选项）",
                 f"提交: {'已点提交按钮' if res.submited else '仅点选，未找到提交按钮'}",
                 f"目录: {run_dir}"],
            )
            return ("submitted_random" if res.submited else "clicked_random"), res.picked_indexes
        self.notifier.send(
            "error", "随机作答也失败 · 待人工",
            [f"随机目标: {letter}", f"原因: {res.error}", f"目录: {run_dir}"],
        )
        return f"random_failed:{res.error[:50]}", res.picked_indexes

    async def _decide(self, page, sol: Solution, dom_count: int, run_dir: Path,
                      t0: float, grabbed, dry_run: bool) -> tuple[str, list[int], bool]:
        picks = sol.picked_indexes
        skip_record = False

        # 4a. 低置信度 → manual 模式直接交回用户；auto 模式看配置照交或跳过
        if sol.confidence < self.threshold:
            if self.fallback_mode == "manual":
                self.log.warning("置信度 %.2f < %.2f → manual 模式，交回用户判断",
                                 sol.confidence, self.threshold)
                self.notifier.send(
                    "manual_review", "低置信度 · 请你人工判断",
                    [f"题干: {sol.question[:120] or '(未识别)'}",
                     f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                     f"理由: {sol.reason or '-'}",
                     "已按 manual 模式跳过自动提交，请手动作答",
                     f"图片: {grabbed.path}", f"目录: {run_dir}"],
                )
                return "manual_review", [], skip_record
            if bool(self.cfg.get("decision.submit_low_confidence", False)):
                self.log.warning("置信度 %.2f 偏低，但配置要求照交", sol.confidence)
            else:
                self.log.warning("置信度 %.2f < %.2f → 不提交", sol.confidence, self.threshold)
                self.notifier.send(
                    "low_confidence", "低置信度 · 已跳过提交",
                    [f"题干: {sol.question[:120] or '(未识别)'}",
                     f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                     f"理由: {sol.reason or '-'}",
                     f"图片: {grabbed.path}", f"目录: {run_dir}"],
                )
                return "skipped_low_confidence", [], skip_record

        # 4b. 选项数不一致 → 视配置重试或放弃
        if dom_count and sol.option_count and dom_count != sol.option_count:
            self.log.warning("选项数不一致 页面=%d 模型=%d", dom_count, sol.option_count)
            if bool(self.cfg.get("decision.retry_on_option_mismatch", True)):
                sol2 = await self.solver.solve(grabbed.path, grabbed.mime, dom_count)
                if sol2.parsed_ok and sol2.option_count == dom_count:
                    sol = sol2
                    picks = sol.picked_indexes
                    # 重试结果同样要过置信度闸：否则低置信答案会绕过 4a 直接提交
                    if sol.confidence < self.threshold:
                        if self.fallback_mode == "manual":
                            self.notifier.send(
                                "manual_review", "低置信度（重试后）· 请你人工判断",
                                [f"题干: {sol.question[:120] or '(未识别)'}",
                                 f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                                 "已按 manual 模式跳过自动提交，请手动作答",
                                 f"目录: {run_dir}"],
                            )
                            return "manual_review", [], skip_record
                        if not bool(self.cfg.get("decision.submit_low_confidence", False)):
                            self.log.warning("重试后置信度 %.2f 仍低于阈值 → 不提交", sol.confidence)
                            self.notifier.send(
                                "low_confidence", "低置信度（重试后）· 已跳过提交",
                                [f"题干: {sol.question[:120] or '(未识别)'}",
                                 f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                                 f"目录: {run_dir}"],
                            )
                            return "skipped_low_confidence", [], skip_record
                elif bool(self.cfg.get("decision.abort_on_mismatch", True)):
                    self.notifier.send(
                        "low_confidence", "选项数不一致 · 已跳过",
                        [f"题干: {sol.question[:120]}", f"页面 {dom_count} / 模型 {sol.option_count}",
                         f"目录: {run_dir}"],
                    )
                    return "skipped_mismatch", [], skip_record
                else:
                    # abort_on_mismatch=false：尊重配置继续往下走，
                    # submitter 里同样放行按序号点击（高风险，仅用户明确要求）
                    self.log.warning(
                        "重试后仍不一致（页面 %d / 模型 %d），abort_on_mismatch=false → 继续按序点击（风险高）",
                        dom_count, sol.option_count,
                    )
            elif bool(self.cfg.get("decision.abort_on_mismatch", True)):
                return "skipped_mismatch", [], skip_record

        # 4b'. 单选保护：模型判定单选却给了多个答案时只保留第一个，
        # 避免在单选页连点多个选项导致"点 B 又点 C、最终留下 C"的串位。
        # multi_choice_min_selected：答案个数达到该数才按多选处理。
        multi_min = int(self.cfg.get("decision.multi_choice_min_selected", 2) or 2)
        is_multi = sol.type == "multiple" or len(picks) >= multi_min
        if not is_multi and len(picks) > 1:
            self.log.warning("模型判定单选(type=%s)却给出 %d 个答案 %s → 只保留第一个",
                             sol.type, len(picks), picks)
            picks = picks[:1]

        # 4c. dry-run 到此为止
        if dry_run:
            self.log.info("[dry-run] 将点击第 %s 个选项（0 基）", picks)
            return "dry_run", picks, True

        # 4d. 演示模式防呆：llm.mock=true 时答案不可信，只模拟提交、绝不点真实页面
        if bool(self.cfg.get("llm.mock", False)):
            self.log.warning("[mock] 演示模式不真实提交（防呆），答案仅作流程演示")
            self.notifier.send(
                "submitted", "演示模式 · 已模拟提交（未点页面）",
                [f"题干: {sol.question[:120] or '(未识别)'}",
                 f"答案: {','.join(sol.answer_letters)} → {sol.answer_text[:3]}",
                 f"置信度: {sol.confidence:.2f}",
                 f"目录: {run_dir}"],
            )
            return "mock_submit", picks, skip_record

        # 4e. 提交
        res = await self.submitter.submit(
            page, picks, sol.option_count or dom_count, run_dir,
            abort_on_mismatch=bool(self.cfg.get("decision.abort_on_mismatch", True)),
        )
        if not res.ok:
            self.notifier.send(
                "error", "回填失败 · 待人工",
                [f"题干: {sol.question[:120]}", f"模型答案: {','.join(sol.answer_letters)}",
                 f"原因: {res.error}", f"目录: {run_dir}"],
            )
            return f"submit_failed:{res.error[:60]}", res.picked_indexes, skip_record

        self.notifier.send(
            "submitted", "已自动提交 ✓" if res.submited else "已选好选项（未找到提交按钮）",
            [f"题干: {sol.question[:120] or '(未识别)'}",
             f"答案: {','.join(sol.answer_letters)} → {sol.answer_text[:3]}",
             f"置信度: {sol.confidence:.2f} · 用时 {(time.time() - t0) * 1000:.0f}ms",
             f"理由: {sol.reason or '-'}",
             f"目录: {run_dir}"],
        )
        return ("submitted" if res.submited else "clicked_only"), res.picked_indexes, skip_record

    def _record(self, run_dir: Path, grabbed, sol: Solution, picked, status: str,
                latency: int, error: str = "") -> None:
        self.store.write_meta(run_dir, {
            "status": status,
            "latency_ms": latency,
            "error": error,
            "image": {"file": grabbed.path.name, "via": grabbed.via,
                      "mime": grabbed.mime, "sha256": grabbed.sha256,
                      "source": grabbed.source_url[:300]},
            "solution": {
                "question": sol.question, "type": sol.type,
                "options": sol.options, "option_count": sol.option_count,
                "answer_letters": sol.answer_letters, "answer_text": sol.answer_text,
                "confidence": sol.confidence, "reason": sol.reason,
                "parsed_ok": sol.parsed_ok,
            },
            "picked_indexes": picked,
            "raw_model_output": sol.raw[:4000],
        })
        self.store.record(
            run_dir=run_dir, img_hash=grabbed.sha256, src=grabbed.source_url[:500],
            question=sol.question, options=sol.options,
            model_answer=",".join(sol.answer_letters), picked=picked,
            confidence=sol.confidence, status=status, latency_ms=latency, error=error,
        )
        self.log.info("← status=%s picked=%s %dms", status, picked, latency)
