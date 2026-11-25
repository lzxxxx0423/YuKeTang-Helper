"""视觉大模型作答：OpenAI 兼容 /chat/completions + 强约束 JSON 解析。"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .settings import Config

SYSTEM_PROMPT = (
    "你是一个做题引擎。用户会给你一张题目截图，图片里包含题干和若干选项。\n"
    "严格只输出一个 JSON 对象，不要输出 markdown 代码块、不要解释、不要多余文字。\n"
    "JSON 字段：\n"
    "  question: 题干的完整文字（自己抄写，不要简写）\n"
    "  type: single | multiple | unknown\n"
    "  options: 数组，每项 {label: \"A\", text: \"选项文字\"}，按图片中从上到下的顺序\n"
    "  option_count: 图片中实际选项个数（整数）\n"
    "  answer_letters: 正确答案的字母数组，例如 [\"B\"] 或 [\"A\",\"C\"]\n"
    "  answer_text: 正确答案的选项文字数组\n"
    "  confidence: 0 到 1 的小数，你对答案正确性的置信度\n"
    "  reason: 不超过 50 字的中文简述\n"
    "规则：\n"
    "1. 只依据图片内容作答，不要臆造题目。\n"
    "2. 图片模糊、被遮挡、看不清选项时，confidence 必须低于 0.5。\n"
    "3. 单选只能给 1 个字母；多选可以给多个。\n"
    "4. 不要输出任何 JSON 之外的内容。"
)

USER_PROMPT_TMPL = (
    "请解析这张题目图片并给出答案。\n"
    "页面上的选项按钮数量为 {dom_option_count}，请你核对图片中的选项数量并与之一致；"
    "若不一致，在 reason 里说明。\n"
    "记住：只输出 JSON。"
)


@dataclass
class Solution:
    question: str = ""
    type: str = "unknown"
    options: list[dict] = field(default_factory=list)
    option_count: int = 0
    answer_letters: list[str] = field(default_factory=list)
    answer_text: list[str] = field(default_factory=list)
    confidence: float = 0.0
    reason: str = ""
    raw: str = ""
    parsed_ok: bool = True
    error: str = ""

    @property
    def picked_indexes(self) -> list[int]:
        """字母 → 0 基下标。A→0, B→1 ..."""
        out = []
        for ch in self.answer_letters:
            ch = ch.strip().upper()
            if len(ch) == 1 and "A" <= ch <= "Z":
                out.append(ord(ch) - ord("A"))
        return sorted(set(out))

    def brief(self) -> str:
        return (
            f"ans:{','.join(self.answer_letters) or '-'} conf:{self.confidence:.2f} "
            f"opts:{self.option_count} type:{self.type}"
        )


def _extract_json(text: str) -> dict:
    if not text:
        raise ValueError("模型返回为空")
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        candidate = s[i : j + 1]
        candidate = re.sub(r",\s*([}\]])", r"\1", candidate)  # 去掉尾逗号
        return json.loads(candidate)
    raise ValueError(f"无法从模型输出中解析 JSON: {s[:200]}")


def _as_letters(value) -> list[str]:
    # 模型答不出时可能给 None / true / false 之类的占位值，
    # 这些字符串里不能硬抠字母（"None" 会抠出小写 e → 误判成答案 E）
    if value is None or isinstance(value, (bool, int, float)):
        return []
    if isinstance(value, str):
        s = value.strip()
        if s.lower() in ("", "none", "null", "true", "false", "nan"):
            return []
        found = re.findall(r"[A-Ha-h]", s)
        return [f.upper() for f in found]
    if isinstance(value, list):
        out: list[str] = []
        for v in value:
            out.extend(_as_letters(v))
        return out
    return []


class Solver:
    def __init__(self, cfg: Config, logger):
        self.cfg = cfg
        self.log = logger
        self.base_url = str(cfg.get("llm.base_url")).rstrip("/")
        self.api_key = str(cfg.get("llm.api_key", ""))
        self.model = str(cfg.get("llm.model", ""))
        self.temperature = float(cfg.get("llm.temperature", 0.0))
        self.max_tokens = int(cfg.get("llm.max_tokens", 800))
        self.timeout = float(cfg.get("llm.timeout_seconds", 60))
        self.retries = int(cfg.get("llm.retries", 1))
        self.extra_headers = dict(cfg.get("llm.extra_headers") or {})

    # ---------- 组装请求 ----------
    def _payload(self, img_path: Path, mime: str, dom_option_count: int,
                 temperature: float, max_tokens: int | None = None) -> dict:
        b64 = base64.b64encode(img_path.read_bytes()).decode()
        mime = mime or "image/png"
        payload: dict = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{b64}"},
                        },
                        {
                            "type": "text",
                            "text": USER_PROMPT_TMPL.format(dom_option_count=dom_option_count or "未知"),
                        },
                    ],
                },
            ],
        }
        # 默认不传 max_tokens：让模型自己决定何时停。
        # deepseek-flash 是推理模型，设了上限会被 reasoning_content 吃光导致 content 为空。
        mt = self.max_tokens if max_tokens is None else max_tokens
        if mt and int(mt) > 0:
            payload["max_tokens"] = int(mt)
        return payload

    async def _call(self, payload: dict) -> dict:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        headers.update({str(k): str(v) for k, v in self.extra_headers.items()})
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            r = await c.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
            if r.status_code >= 300:
                raise RuntimeError(f"LLM HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"LLM 响应结构异常: {str(data)[:300]}") from e
        msg = choice.get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):  # 少数网关返回分段
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return {
            "content": str(content or ""),
            "reasoning": str(msg.get("reasoning_content") or ""),
            "finish_reason": str(choice.get("finish_reason") or ""),
            "usage": data.get("usage") or {},
        }

    def _parse(self, text: str) -> Solution:
        sol = Solution(raw=text)
        try:
            obj = _extract_json(text)
        except Exception as e:
            sol.parsed_ok = False
            sol.error = str(e)
            return sol
        sol.question = str(obj.get("question", "") or "").strip()
        sol.type = str(obj.get("type", "unknown") or "unknown").strip().lower()
        raw_opts = obj.get("options")
        parsed_opts: list[dict] = []
        if isinstance(raw_opts, dict):
            # 模型有时给 {"A": "2F(x)", "B": "F(2x)"}
            for k, v in raw_opts.items():
                parsed_opts.append({"label": str(k).strip().upper()[:2], "text": str(v)})
        elif isinstance(raw_opts, list):
            for i, o in enumerate(raw_opts):
                if isinstance(o, dict):
                    label = str(o.get("label") or o.get("key") or o.get("letter")
                                or chr(ord("A") + i))
                    text = str(o.get("text") or o.get("content") or o.get("value") or "")
                    parsed_opts.append({"label": label.strip().upper()[:2], "text": text})
                else:
                    parsed_opts.append({"label": chr(ord("A") + i), "text": str(o)})
        if parsed_opts:
            parsed_opts.sort(key=lambda o: str(o.get("label", "")))
            sol.options = parsed_opts
        try:
            sol.option_count = int(obj.get("option_count") or len(sol.options) or 0)
        except (TypeError, ValueError):
            sol.option_count = len(sol.options)
        sol.answer_letters = _as_letters(obj.get("answer_letters") or obj.get("answer") or [])
        at = obj.get("answer_text")
        sol.answer_text = [str(x) for x in at] if isinstance(at, list) else ([str(at)] if at else [])
        try:
            sol.confidence = max(0.0, min(1.0, float(obj.get("confidence", 0))))
        except (TypeError, ValueError):
            sol.confidence = 0.0
        sol.reason = str(obj.get("reason", "") or "")
        if not sol.answer_letters:
            sol.parsed_ok = False
            sol.error = "JSON 里没有可用答案"
        return sol

    # ---------- 对外 ----------
    async def solve(self, img_path: Path, mime: str, dom_option_count: int = 0) -> Solution:
        """注意：deepseek-flash 是推理模型，会先花 token 写 reasoning_content，
        再用 content 输出答案。max_tokens 给小了会被思考过程吃光（finish_reason=length，
        content 为空）。这里检测到截断就自动翻倍重试。"""
        # 尝试次数 = 1(首次) + retries(基础重试) + 2(截断自愈预留)。
        # 即 retries: 1 时最多调 4 次 API，按调用次数计费时注意。
        attempts = 1 + max(0, self.retries) + 2  # 额外两次留给"截断后加大重试"
        temp = self.temperature
        max_tokens = self.max_tokens
        last: Solution | None = None
        for i in range(attempts):
            payload = self._payload(img_path, mime, dom_option_count, temp, max_tokens)
            try:
                resp = await self._call(payload)
            except Exception as e:
                self.log.warning("调用失败: %s", e)
                last = Solution(parsed_ok=False, error=str(e))
                temp = min(0.4, temp + 0.2)
                continue

            content = resp["content"]
            finish = resp["finish_reason"]
            usage = resp.get("usage") or {}
            r_tok = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")

            # 兜底：万一 API 侧仍有隐藏上限导致截断，显式给一个更大的值重试
            if not content.strip() and finish == "length":
                if max_tokens and max_tokens > 0:
                    grown = min(max_tokens * 2, 32768)
                else:
                    grown = 8192  # 之前没传上限还被截断 → 说明必须显式给值
                self.log.warning(
                    "第 %d 次：输出被截断（finish_reason=length, reasoning=%s）→ 用 max_tokens=%d 重试",
                    i + 1, r_tok, grown,
                )
                max_tokens = grown
                last = Solution(parsed_ok=False, error="输出被截断，已加大预算重试")
                continue

            sol = self._parse(content)
            if sol.parsed_ok:
                self.log.info("模型第 %d 次: %s", i + 1, sol.brief())
                return sol

            # content 空但推理里有结论时，兜底从推理尾部捞 JSON
            if not content.strip() and resp.get("reasoning"):
                salvaged = self._salvage(resp["reasoning"])
                if salvaged is not None:
                    self.log.info("模型第 %d 次: 从 reasoning 兜底提取成功 %s", i + 1, salvaged.brief())
                    return salvaged

            last = sol
            self.log.warning("解析失败(%s)，准备重试", sol.error)
            temp = min(0.4, temp + 0.2)  # 重试时略微升温，换个采样
        return last or Solution(parsed_ok=False, error="未知失败")

    def _salvage(self, reasoning: str) -> Solution | None:
        """从 reasoning_content 末尾尝试提取完整 JSON（模型有时把答案写在推理里）。"""
        idx = reasoning.rfind("{")
        while idx != -1:
            chunk = reasoning[idx:]
            try:
                sol = self._parse(chunk)
                if sol.parsed_ok:
                    return sol
            except Exception:
                pass
            idx = reasoning.rfind("{", 0, idx)
        return None
