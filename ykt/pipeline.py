"""处理链：抓图 → 识别 → 决策 → 回填 → 告警 → 留痕。"""

from __future__ import annotations

import random
import time
from pathlib import Path

from . import grabber
from .notify import Notifier
from .settings import Config
from .solver import FAILURE_LABELS, Solution, Solver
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
                "failure_category": sol.failure_category,
                "failure_detail": sol.failure_detail or sol.error,
            })
            self.state.push_history({
                "time": time.strftime("%H:%M:%S"),
                "question": (sol.question or sol.failure_reason or "(未识别)")[:80],
                "answer": ",".join(sol.answer_letters) or "-",
                "confidence": round(sol.confidence, 2),
                "status": status,
                "latency_ms": latency,
            })
        except Exception:
            pass

    def _log_failure(
        self,
        *,
        run_dir: Path,
        grabbed,
        sol: Solution,
        status: str,
        category: str,
        category_label: str,
        detail: str,
        dom_count: int,
        latency: int,
        write_file: bool = True,
    ) -> None:
        """统一把每次失败/跳过的原因写进实时日志（控制台+面板）与持久化失败日志。"""
        r_tok = (sol.usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        summary = (
            f"答题未正常提交 [{status}] | 分类={category_label}({category}) | "
            f"原因={detail} | 页面选项={dom_count} 模型选项={sol.option_count} "
            f"置信度={sol.confidence:.2f} finish={sol.finish_reason or '-'} "
            f"reasoning_tokens={r_tok} 耗时={latency}ms | 目录={run_dir.name}"
        )
        if sol.failure_reason:
            summary += f" | 模型自述={sol.failure_reason}"
        elif sol.reason:
            summary += f" | 模型理由={sol.reason}"
        if sol.reasoning_tail and not sol.raw.strip():
            summary += f" | 思考尾部={sol.reasoning_tail[-120:]}"
        self.log.error("%s", summary)
        if not write_file:
            return

        self.store.log_failure({
            "status": status,
            "category": category,
            "category_label": category_label,
            "detail": detail,
            "question": sol.question[:200],
            "model_failure_reason": sol.failure_reason,
            "model_reason": sol.reason,
            "dom_options": dom_count,
            "model_options": sol.option_count,
            "confidence": sol.confidence,
            "finish_reason": sol.finish_reason,
            "usage": sol.usage,
            "latency_ms": latency,
            "run_dir": str(run_dir),
            "image_path": str(grabbed.path) if grabbed else "",
            "attempts": sol.attempts_log,
            "reasoning_tail": sol.reasoning_tail,
            "raw_output": sol.raw,
        })

    async def handle(self, *, page=None, selector: str = "", src: str = "",
                     image_path: Path | None = None, dry_run: bool = False):
        t0 = time.time()
        run_dir = self.store.new_run_dir("q")
        self.log.info("→ run_dir=%s", run_dir.name)

        # 1. 抓图：本地文件（回放） > src 原图 > 元素截图
        try:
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
        except Exception as e:
            latency = int((time.time() - t0) * 1000)
            detail = f"抓取题目图片失败（src 与元素截图均异常）：{e}"
            sol = Solution(
                parsed_ok=False, error=detail[:200],
                failure_category="grab_failed", failure_detail=detail,
            )
            self._log_failure(
                run_dir=run_dir, grabbed=None, sol=sol, status="grab_failed",
                category="grab_failed", category_label="抓取题目图片失败",
                detail=detail, dom_count=0, latency=latency, write_file=not dry_run,
            )
            if not dry_run:
                self.notifier.send("error", "抓图失败 · 待人工", [detail, f"目录: {run_dir}"])
                self.store.write_meta(run_dir, {
                    "status": "grab_failed", "latency_ms": latency, "error": detail,
                    "source": src[:300],
                })
                self.store.record(
                    run_dir=run_dir, img_hash="", src=src[:500],
                    question="", options=[], model_answer="", picked=[],
                    confidence=0.0, status="grab_failed", latency_ms=latency, error=detail,
                )
            self._push_history(sol, "grab_failed", [], latency)
            self._push(stage="监听中 · 等待下一题")
            return sol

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
            cat = sol.failure_category or "unknown"
            cat_label = FAILURE_LABELS.get(cat, "识别失败")
            detail = sol.failure_detail or sol.error or "未知原因"

            # 模型答不出来 → auto 模式按配置随机选；manual 模式交回用户判断（均记录完整原因）
            if (self.fallback_mode == "auto"
                    and bool(self.cfg.get("decision.random_on_failure", True))
                    and not dry_run and dom_count >= 1):
                status, picked = await self._random_submit(page, dom_count, run_dir, detail)
                self._log_failure(
                    run_dir=run_dir, grabbed=grabbed, sol=sol, status=status,
                    category=cat, category_label=f"{cat_label}（已随机兜底）",
                    detail=detail, dom_count=dom_count, latency=latency,
                )
                self._record(run_dir, grabbed, sol, picked=picked, status=status,
                             latency=latency, error=f"[{cat_label}] {detail}")
                self._push_history(sol, status, picked, latency)
                self._push(stage="监听中 · 等待下一题")
                return sol

            self._log_failure(
                run_dir=run_dir, grabbed=grabbed, sol=sol, status="parse_failed",
                category=cat, category_label=cat_label,
                detail=detail, dom_count=dom_count, latency=latency, write_file=not dry_run,
            )
            if not dry_run:
                self._record(run_dir, grabbed, sol, picked=[], status="parse_failed",
                             latency=latency, error=f"[{cat_label}] {detail}")
                if self.fallback_mode == "manual":
                    self.notifier.send(
                        "manual_review", f"模型答不出来（{cat_label}）· 请人工作答",
                        [f"题目图: {grabbed.path.name}", f"原因: {detail[:180]}",
                         f"页面选项: {dom_count} 个" if dom_count else "页面上没找到选项按钮",
                         "已按 manual 模式跳过自动提交，请手动作答",
                         f"目录: {run_dir}"],
                    )
                else:
                    self.notifier.send(
                        "error", f"识别失败 · {cat_label}",
                        [f"题目图: {grabbed.path.name}", f"原因: {detail[:180]}",
                         f"页面选项: {dom_count} 个" if dom_count else "页面上没找到选项按钮",
                         f"目录: {run_dir}"],
                    )
            self._push_history(sol, "parse_failed", [], latency)
            self._push(stage="监听中 · 等待下一题")
            return sol

        # 4. 决策
        status, picked, skip_record, err_cat, err_label, err_detail = await self._decide(
            page, sol, dom_count, run_dir, t0, grabbed, dry_run
        )
        latency = int((time.time() - t0) * 1000)
        if err_detail:
            self._log_failure(
                run_dir=run_dir, grabbed=grabbed, sol=sol, status=status,
                category=err_cat or status, category_label=err_label or status,
                detail=err_detail, dom_count=dom_count, latency=latency,
                write_file=not dry_run,
            )
        if not skip_record:
            self._record(run_dir, grabbed, sol, picked=picked, status=status,
                         latency=latency, error=err_detail)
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

    async def _random_submit(
        self, page, option_count: int, run_dir: Path, failure_reason: str = ""
    ) -> tuple[str, list[int]]:
        """模型没给出答案时，随机挑一个选项交上去，保证不留空。"""
        idx = random.randrange(option_count)
        letter = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
        self.log.warning(
            "模型答不出来（%s）→ 随机选题: 第 %d 个（%s），共 %d 个选项",
            failure_reason or "原因未知", idx + 1, letter, option_count,
        )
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
                 f"失败原因: {failure_reason[:120] or '未知'}",
                 f"提交: {'已点提交按钮' if res.submited else '仅点选，未找到提交按钮'}",
                 f"目录: {run_dir}"],
            )
            return ("submitted_random" if res.submited else "clicked_random"), res.picked_indexes
        self.notifier.send(
            "error", "随机作答也失败 · 待人工",
            [f"随机目标: {letter}", f"原因: {res.error}", f"目录: {run_dir}"],
        )
        return f"random_failed:{res.error[:50]}", res.picked_indexes

    async def _decide(
        self, page, sol: Solution, dom_count: int, run_dir: Path,
        t0: float, grabbed, dry_run: bool,
    ) -> tuple[str, list[int], bool, str, str, str]:
        picks = sol.picked_indexes
        skip_record = False

        # 4a. 低置信度 → manual 模式直接交回用户；auto 模式看配置照交或跳过
        if sol.confidence < self.threshold:
            low_reason = (
                f"模型置信度 {sol.confidence:.2f} 低于阈值 {self.threshold:.2f}，"
                f"候选答案={','.join(sol.answer_letters) or '-'}"
                + (f"，模型自述无法确定原因={sol.failure_reason}" if sol.failure_reason else "")
                + (f"，理由={sol.reason}" if sol.reason else "")
            )
            if self.fallback_mode == "manual":
                self.log.warning("%s → manual 模式，交回用户判断", low_reason)
                if not dry_run:
                    self.notifier.send(
                        "manual_review", "低置信度 · 请你人工判断",
                        [f"题干: {sol.question[:120] or '(未识别)'}",
                         f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                         f"原因: {sol.failure_reason or sol.reason or '-'}",
                         "已按 manual 模式跳过自动提交，请手动作答",
                         f"图片: {grabbed.path}", f"目录: {run_dir}"],
                    )
                return (
                    "manual_review", [], dry_run,
                    "low_confidence", "模型把握不足/疑似看不懂题目（转人工判断）", low_reason,
                )
            if bool(self.cfg.get("decision.submit_low_confidence", False)):
                self.log.warning("%s → 配置要求照交", low_reason)
            else:
                self.log.warning("%s → 不提交", low_reason)
                if not dry_run:
                    self.notifier.send(
                        "low_confidence", "低置信度 · 已跳过提交",
                        [f"题干: {sol.question[:120] or '(未识别)'}",
                         f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                         f"原因: {sol.failure_reason or sol.reason or '-'}",
                         f"图片: {grabbed.path}", f"目录: {run_dir}"],
                    )
                return (
                    "skipped_low_confidence", [], dry_run,
                    "low_confidence", "模型把握不足/疑似看不懂题目（低置信度拦截）", low_reason,
                )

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
                        low_reason2 = (
                            f"重试后置信度 {sol.confidence:.2f} 仍低于阈值 {self.threshold:.2f}，"
                            f"候选答案={','.join(sol.answer_letters) or '-'}"
                            + (f"，模型自述={sol.failure_reason}" if sol.failure_reason else "")
                            + (f"，理由={sol.reason}" if sol.reason else "")
                        )
                        if self.fallback_mode == "manual":
                            if not dry_run:
                                self.notifier.send(
                                    "manual_review", "低置信度（重试后）· 请你人工判断",
                                    [f"题干: {sol.question[:120] or '(未识别)'}",
                                     f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                                     f"原因: {sol.failure_reason or sol.reason or '-'}",
                                     "已按 manual 模式跳过自动提交，请手动作答",
                                     f"目录: {run_dir}"],
                                )
                            return (
                                "manual_review", [], dry_run,
                                "low_confidence", "重试后仍把握不足（转人工判断）", low_reason2,
                            )
                        if not bool(self.cfg.get("decision.submit_low_confidence", False)):
                            self.log.warning("%s → 不提交", low_reason2)
                            if not dry_run:
                                self.notifier.send(
                                    "low_confidence", "低置信度（重试后）· 已跳过提交",
                                    [f"题干: {sol.question[:120] or '(未识别)'}",
                                     f"模型答案: {','.join(sol.answer_letters) or '-'} (conf {sol.confidence:.2f})",
                                     f"原因: {sol.failure_reason or sol.reason or '-'}",
                                     f"目录: {run_dir}"],
                                )
                            return (
                                "skipped_low_confidence", [], dry_run,
                                "low_confidence", "重试后仍把握不足（低置信度拦截）", low_reason2,
                            )
                elif bool(self.cfg.get("decision.abort_on_mismatch", True)):
                    mm_detail = (
                        f"页面检测到 {dom_count} 个选项按钮，但模型两次识别结果均不一致"
                        f"（首次={sol.option_count}，重试={sol2.option_count if sol2.parsed_ok else '解析失败'}；"
                        f"模型说明={sol.failure_reason or sol.reason or '无'}）"
                    )
                    self.notifier.send(
                        "low_confidence", "选项数不一致 · 已跳过",
                        [f"题干: {sol.question[:120]}", f"页面 {dom_count} / 模型 {sol.option_count}",
                         f"目录: {run_dir}"],
                    )
                    return (
                        "skipped_mismatch", [], skip_record,
                        "option_mismatch", "页面与图片选项数量不一致（放弃提交）", mm_detail,
                    )
                else:
                    self.log.warning(
                        "重试后仍不一致（页面 %d / 模型 %d），abort_on_mismatch=false → 继续按序点击（风险高）",
                        dom_count, sol.option_count,
                    )
            elif bool(self.cfg.get("decision.abort_on_mismatch", True)):
                mm_detail = f"页面选项 {dom_count} 个与模型识别 {sol.option_count} 个不一致，配置为直接放弃"
                return (
                    "skipped_mismatch", [], skip_record,
                    "option_mismatch", "页面与图片选项数量不一致（放弃提交）", mm_detail,
                )

        # 4b'. 单选保护：模型判定单选/判断却给了多个答案时只保留第一个，
        # 避免在单选页连点多个选项导致"点 B 又点 C、最终留下 C"的串位。
        multi_min = int(self.cfg.get("decision.multi_choice_min_selected", 2) or 2)
        is_multi = sol.type == "multiple" or (sol.type not in ("single", "judge") and len(picks) >= multi_min)
        if not is_multi and len(picks) > 1:
            self.log.warning("模型判定单选/判断(type=%s)却给出 %d 个答案 %s → 只保留第一个",
                             sol.type, len(picks), picks)
            picks = picks[:1]

        # 4c. dry-run 到此为止
        if dry_run:
            self.log.info("[dry-run] 将点击第 %s 个选项（0 基）", picks)
            return "dry_run", picks, True, "", "", ""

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
            return "mock_submit", picks, skip_record, "", "", ""

        # 4e. 提交
        res = await self.submitter.submit(
            page, picks, sol.option_count or dom_count, run_dir,
            abort_on_mismatch=bool(self.cfg.get("decision.abort_on_mismatch", True)),
        )
        if not res.ok:
            sub_detail = f"模型已给出答案 {','.join(sol.answer_letters)}，但页面回填失败：{res.error}"
            self.notifier.send(
                "error", "回填失败 · 待人工",
                [f"题干: {sol.question[:120]}", f"模型答案: {','.join(sol.answer_letters)}",
                 f"原因: {res.error}", f"目录: {run_dir}"],
            )
            return (
                f"submit_failed:{res.error[:60]}", res.picked_indexes, skip_record,
                "submit_failed", "页面点选或提交失败", sub_detail,
            )

        if not res.submited:
            click_detail = f"已点选 {','.join(sol.answer_letters)}，但未能确认提交：{res.error or '未找到可见提交按钮'}"
            self.notifier.send(
                "submitted", "已选好选项（未找到提交按钮）",
                [f"题干: {sol.question[:120] or '(未识别)'}",
                 f"答案: {','.join(sol.answer_letters)} → {sol.answer_text[:3]}",
                 f"原因: {click_detail}",
                 f"目录: {run_dir}"],
            )
            return (
                "clicked_only", res.picked_indexes, skip_record,
                "submit_button_missing", "仅点选选项，未点到提交按钮", click_detail,
            )

        self.notifier.send(
            "submitted", "已自动提交 ✓",
            [f"题干: {sol.question[:120] or '(未识别)'}",
             f"答案: {','.join(sol.answer_letters)} → {sol.answer_text[:3]}",
             f"置信度: {sol.confidence:.2f} · 用时 {(time.time() - t0) * 1000:.0f}ms",
             f"理由: {sol.reason or '-'}",
             f"目录: {run_dir}"],
        )
        return "submitted", res.picked_indexes, skip_record, "", "", ""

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
                "failure_reason": sol.failure_reason,
                "parsed_ok": sol.parsed_ok,
            },
            "diagnostics": {
                "failure_category": sol.failure_category,
                "failure_label": FAILURE_LABELS.get(sol.failure_category, ""),
                "failure_detail": sol.failure_detail,
                "finish_reason": sol.finish_reason,
                "usage": sol.usage,
                "reasoning_tail": sol.reasoning_tail,
                "attempts": sol.attempts_log,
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
