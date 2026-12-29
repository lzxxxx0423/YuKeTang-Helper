"""config.yaml 加载 + 点号访问 + 缺省值兜底。"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "browser": {
        "user_data_dir": "./.browser-profile",
        "headless": False,
        "channel": "",
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "viewport": {"width": 1600, "height": 1000},
        "slow_mo": 0,
        "start_url": "https://changjiang.yuketang.cn/",
        "login_grace_seconds": 90,
        "resume_last_page": True,
        "alive_selectors": [".user-avatar", ".avatar"],
        "alive_fail_threshold": 2,
    },
    "watch": {
        "image_container_selectors": [
            ".page-exercise img.cover",
            ".page-exercise img",
            ".exercise img, .question img, .problem img",
            "[class*='question'] img, [class*='exercise'] img",
        ],
        "poll_interval_ms": 1000,
        "observer_debounce_ms": 400,
        "dedupe_ttl_seconds": 30,
        "cooldown_after_submit_seconds": 5,
        "scan_existing_on_start": False,
        # 只处理这些域名下的页面图片（防恶意页面伪造题目入口做 SSRF/数据外发）
        "allowed_domains": ["yuketang.cn"],
    },
    "dev": {
        # 开启后才暴露 /api/eval 等调试接口（dev/ 脚本依赖）。
        # 开启时面板会把当前 token 写到 .panel-token 供 dev 脚本读取。
        "enable_remote_eval": False,
    },
    "options": {
        "selectors": [
            ".page-exercise .options-label",
            ".slide__wrap .options-label",
            ".options-label",
            ".option-item, .choice-item, .answer-item",
        ],
        "submit_selectors": [
            ".page-exercise .submit-btn",
            ".slide__wrap .submit-btn",
            ".submit-btn, .confirm-btn, .answer-submit",
        ],
        "order_matches_dom": True,
        "option_order_map": {},
        "click_settle_ms": 350,
    },
    "llm": {
        "provider": "custom",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "",
        "temperature": 0.0,
        "max_tokens": 0,  # 0 = 不下发该参数（推理模型预算全给输出，防截断）
        "timeout_seconds": 60,
        "retries": 1,
        "extra_headers": {},
        "include_page_context": False,
    },
    "decision": {
        "confidence_threshold": 0.85,
        # fallback_mode:
        #   auto   = 模型答不出来/低置信时按下面两项自动处理（原有模式）
        #   manual = 一律不提交，推送给你人工判断
        "fallback_mode": "auto",
        "random_on_failure": True,       # 仅 fallback_mode=auto 时生效
        "submit_low_confidence": False,  # 仅 fallback_mode=auto 时生效
        "retry_on_option_mismatch": True,
        "abort_on_mismatch": True,
        "multi_choice_min_selected": 2,
    },
    "notify": {
        "enabled": True,
        "desktop": True,
        "desktop_mode": "popup",
        "popup_width": 340,
        "popup_height": 112,
        "popup_seconds": 6,
        "kind": "wecom",
        "webhook_url": "",
        "events": {
            "submitted": True,
            "random_submitted": True,
            "low_confidence": True,
            "manual_review": True,
            "session_dead": True,
            "error": True,
        },
        "timeout_seconds": 10,
    },
    "storage": {
        "runs_dir": "./runs",
        "db_path": "./data/answers.db",
        "error_log_path": "./data/failures.log",
        "keep_days": 30,
    },
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    """点号取值 + 路径相对化。"""

    def __init__(self, data: dict[str, Any], path: Path):
        self._data = data
        self.path = path
        self.base_dir = path.parent

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self._data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur if cur is not None else default

    def path_of(self, dotted: str, default: str) -> Path:
        raw = str(self.get(dotted, default))
        p = Path(raw)
        return p if p.is_absolute() else (self.base_dir / p)

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    def masked_summary(self) -> str:
        key = str(self.get("llm.api_key", ""))
        shown = (key[:6] + "..." + key[-4:]) if len(key) > 12 else ("<未设置>" if not key else "***")
        return (
            f"model={self.get('llm.model')} base_url={self.get('llm.base_url')} "
            f"key={shown} threshold={self.get('decision.confidence_threshold')}"
        )

    def save_llm_settings(self, provider: str, base_url: str, api_key: str,
                          model: str, fallback_mode: str) -> None:
        """面板保存设置：更新内存中的配置并整体回写 config.yaml。

        只接受面板显式传入的值（api_key 为空表示不改动），不回读旧文件，
        避免把任何历史内容夹带进新配置。回写会丢失注释，完整注释见
        config.example.yaml。
        """
        llm = self._data.setdefault("llm", {})
        llm["provider"] = provider
        llm["base_url"] = base_url
        if api_key:  # 空 = 不改动原 key
            llm["api_key"] = api_key
        llm["model"] = model
        self._data.setdefault("decision", {})["fallback_mode"] = fallback_mode
        header = "# 本文件由控制面板回写，详细注释见 config.example.yaml\n"
        self.path.write_text(header + yaml.safe_dump(
            self._data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def load(path: str | Path) -> Config:
    p = Path(path).expanduser()
    if not p.exists():
        from .config_template import CONFIG_TEMPLATE

        p.write_text(CONFIG_TEMPLATE, encoding="utf-8")
        raw: dict[str, Any] = {}
    else:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise SystemExit(f"config 格式不对，需要 mapping: {p}")
    return Config(_deep_merge(DEFAULTS, raw), p)
