"""入口。

用法:
  python main.py                       # 正式运行：浏览器监听 + 自动作答
  python main.py --panel               # 图形面板（推荐）
  python main.py --dry-run -f a.png    # 只识别不点页面（验证模型配置）
  python main.py --check-model         # 校验配置的模型是否支持图片输入
  python main.py --once                # 起浏览器、扫一轮、退出（校准选择器用）
  python main.py --stats               # 看最近答题记录
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

import yaml

from ykt import settings
from ykt.notify import Notifier
from ykt.pipeline import Pipeline
from ykt.store import Store


def setup_logging(verbose: bool, state=None) -> logging.Logger:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("playwright").setLevel(logging.WARNING)
    log = logging.getLogger("ykt")
    if state is not None:
        from ykt.state import StateLogHandler

        h = StateLogHandler(state)
        h.setLevel(logging.DEBUG if verbose else logging.INFO)
        h.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(h)
    return log


def build(cfg, log):
    store = Store(
        cfg.path_of("storage.db_path", "./data/answers.db"),
        cfg.path_of("storage.runs_dir", "./runs"),
        cfg.path_of("storage.error_log_path", "./data/failures.log"),
    )
    notifier = Notifier(cfg, log)
    pipeline = Pipeline(cfg, log, store, notifier)
    return store, notifier, pipeline


def preflight(cfg, log) -> list[str]:
    warn: list[str] = []
    import importlib.util

    if importlib.util.find_spec("playwright") is None:
        warn.append("未安装 playwright → 先 pip install -r requirements.txt 再 python -m playwright install chromium")
    if cfg.get("llm.mock", False):
        return warn  # 演示模式不需要 key
    key = str(cfg.get("llm.api_key", ""))
    if not key or key.startswith("sk-REPLACE") or "REPLACE_ME" in key:
        warn.append("llm.api_key 还是占位符 → 识别一定失败")
    model = str(cfg.get("llm.model", "")).strip()
    if not model:
        warn.append("llm.model 为空 → 需要填一个支持图片输入的模型名")
    else:
        from ykt.models import classify_model

        kind, why = classify_model(model)
        if kind == "text":
            # 已知纯文本模型：识别一定失败，直接拦下
            warn.append(f"❌ llm.model={model} 是纯文本模型，读不了题图（{why}）→ 请换多模态模型")
        elif kind == "unknown":
            warn.append(f"llm.model={model} 不在已知多模态名单里 → 先跑 python main.py --check-model 验证")
    base_url = str(cfg.get("llm.base_url", ""))
    if base_url.startswith("http://"):
        from urllib.parse import urlparse

        if (urlparse(base_url).hostname or "") not in ("127.0.0.1", "localhost"):
            warn.append(f"llm.base_url 是 http:// 明文端点 → API key 会被中间人窃取，请改 https")
    url = str(cfg.get("notify.webhook_url", ""))
    if cfg.get("notify.enabled") and "REPLACE_ME" in url:
        warn.append("notify.webhook_url 还是占位符 → 通知不会到达手机")
    if cfg.get("browser.headless"):
        warn.append("browser.headless=true → 雨课堂风控不友好，建议 false")
    return warn


# ---------------- dry-run 回放 ----------------
async def run_dry(cfg, log, files: list[Path]) -> int:
    store, _notifier, pipeline = build(cfg, log)
    if not files:
        log.error("dry-run 需要图片：--fixtures fixtures/q1.png")
        return 2
    rules = cfg.get("options.option_order_map") or {}
    bad = 0
    for f in files:
        if not f.exists():
            log.error("文件不存在: %s", f)
            bad += 1
            continue
        log.info("=== 回放 %s ===", f.name)
        try:
            sol = await pipeline.handle(image_path=f, dry_run=True)
        except Exception as e:
            log.exception("回放异常: %s", e)
            bad += 1
            continue
        if not sol.parsed_ok:
            log.error("❌ 解析失败 [%s]: %s", sol.failure_category or "unknown",
                      sol.failure_detail or sol.error)
            bad += 1
            continue
        conf_ok = sol.confidence >= float(cfg.get("decision.confidence_threshold", 0.85))
        print("-" * 62)
        print(f"题干: {sol.question}")
        for o in sol.options:
            print(f"  {o.get('label')}. {o.get('text')}")
        print(f"判定: {','.join(sol.answer_letters) or '-'}  类型={sol.type}  "
              f"置信度={sol.confidence:.2f} {'✓' if conf_ok else '✗(会被跳过)'}")
        print(f"将点击(DOM 0 基): {sol.picked_indexes if not rules else '按 option_order_map 映射'}")
        print(f"理由: {sol.reason}")
        print("-" * 62)
        if not conf_ok:
            bad += 1
    log.info("回放完成：%d 个文件，%d 个不达标", len(files), bad)
    store.close()
    return 0


# ---------------- 统计 ----------------
def run_stats(cfg, log) -> int:
    store = Store(
        cfg.path_of("storage.db_path", "./data/answers.db"),
        cfg.path_of("storage.runs_dir", "./runs"),
        cfg.path_of("storage.error_log_path", "./data/failures.log"),
    )
    rows = store.recent_details(30)
    if not rows:
        print("还没有记录。")
        return 0
    print(f"{'时间':19s} {'置信':>5s}  {'状态':22s} {'答案':8s} 题干 / 失败原因")
    for ts, conf, status, ans, q, picked, err in rows:
        summary = (q or "")[:36]
        if err:
            summary = f"{summary} | 原因: {err[:60]}" if summary else f"原因: {err[:80]}"
        print(f"{ts:19s} {conf:5.2f}  {status:22s} {ans or '-':8s} {summary}")
    store.close()
    return 0


# ---------------- 正式监听 ----------------
async def run_watch(cfg, log, once: bool) -> int:
    from ykt import browser as browser_mod
    from ykt.watcher import Watcher

    store, notifier, pipeline = build(cfg, log)
    pruned = store.prune(int(cfg.get("storage.keep_days", 30)))
    if pruned:
        log.info("清理过期 run 目录 %d 个", pruned)

    stop = asyncio.Event()

    def _stop(*_):
        log.info("收到停止信号，准备退出...")
        stop.set()

    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _stop)
            except (NotImplementedError, RuntimeError):
                signal.signal(sig, _stop)  # Windows 兜底
    except Exception:
        pass

    br = browser_mod.Browser(cfg, log)
    try:
        await br.start()
    except SystemExit:
        store.close()
        raise
    try:
        await br.goto_start()
        await br.wait_login()
        watcher = Watcher(cfg, log, pipeline)
        await watcher.install_init_script(br.context)  # 抗页面跳转
        await watcher.inject(br.page)

        if once:
            log.info("--once：扫一轮")
            n = await watcher.scan(br.page)
            await asyncio.sleep(15)  # 给异步处理链一点时间跑完
            log.info("命中 %d 题；统计 %s", n, watcher.stats)
            return 0

        async def keepalive():
            while not stop.is_set():
                await asyncio.sleep(15)
                if stop.is_set():
                    return
                try:
                    await br.check_session()
                except browser_mod.SessionDead as e:
                    log.error("%s", e)
                    notifier.send("session_dead", "登录态失效 · 已停止",
                                  [str(e), "请在浏览器窗口重新扫码后重启程序"])
                    stop.set()
                    return

        await asyncio.gather(
            watcher.run_loop(br.page, stop),
            keepalive(),
            return_exceptions=True,
        )
        return 0
    finally:
        await br.close()
        store.close()


# ---------------- 模型多模态校验 ----------------
def run_check_model(cfg, log) -> int:
    from ykt.models import classify_model, test_vision_support

    base_url = str(cfg.get("llm.base_url", ""))
    api_key = str(cfg.get("llm.api_key", ""))
    model = str(cfg.get("llm.model", ""))
    kind, why = classify_model(model)
    print(f"模型: {model}")
    print(f"静态分类: {kind} — {why}")
    if kind == "text":
        print("在线校验: 跳过（已知纯文本模型，读不了题图，请换多模态模型）")
        return 1
    if not base_url or not api_key or not model:
        print("在线校验: base_url / api_key / model 有空项，无法校验")
        return 1
    ok, msg = asyncio.run(test_vision_support(base_url, api_key, model))
    print(f"在线校验: {'✓ 通过' if ok else '✗ 未通过'} — {msg}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="雨课堂 · 随堂题监听与自动作答",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("-c", "--config", default="config.yaml")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="不点页面，只识别")
    ap.add_argument("-f", "--fixtures", nargs="*", type=Path, default=[],
                    help="dry-run 用的本地题图")
    ap.add_argument("--once", action="store_true", help="起浏览器只扫一轮")
    ap.add_argument("--stats", action="store_true", help="查看最近答题记录")
    ap.add_argument("--check-model", action="store_true",
                    help="校验配置的模型是否真的支持图片输入")
    ap.add_argument("--panel", action="store_true",
                    help="打开本地面板（不自动开始监听，在面板里点开始）")
    ap.add_argument("--panel-port", type=int, default=None, help="面板端口，默认自动")
    ap.add_argument("--no-window", action="store_true", help="面板只起服务，不弹应用窗口")
    ap.add_argument("--mock", action="store_true", help="演示模式：用本地假模型，不需要 api_key")
    args = ap.parse_args(argv)

    if args.stats:
        return run_stats(settings.load(args.config), setup_logging(args.verbose))

    if args.check_model:
        cfg = settings.load(args.config)
        return run_check_model(cfg, setup_logging(args.verbose))

    if args.panel:
        from ykt.app import App
        from ykt import panel

        app = App(args.config, mock=True if args.mock else None)
        log = setup_logging(args.verbose, app.state)
        for w in preflight(app.cfg, log):
            log.warning("⚠ %s", w)
        log.info("配置就绪: %s", app.cfg.masked_summary())
        try:
            panel.serve(app, open_window=not args.no_window, port=args.panel_port)
        except KeyboardInterrupt:
            pass
        return 0

    cfg = settings.load(args.config)
    log = setup_logging(args.verbose)

    for w in preflight(cfg, log):
        log.warning("⚠ %s", w)
    log.info("配置就绪: %s", cfg.masked_summary())

    if args.dry_run:
        return asyncio.run(run_dry(cfg, log, args.fixtures))
    return asyncio.run(run_watch(cfg, log, args.once))


if __name__ == "__main__":
    sys.exit(main())
