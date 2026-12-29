"""视觉大模型作答：OpenAI 兼容 /chat/completions + 容错 JSON 解析 + 失败原因精确分类。"""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .settings import Config

SYSTEM_PROMPT = (
    "你是一个严谨的课堂客观题做题引擎。用户会提供一张题目图片（包含题干和若干选项）。\n"
    "请先仔细阅读图片中的每一个字、符号、上下标和数学公式，再逐项验证推理，最后严格只输出一个合法 JSON 对象。\n"
    "不要输出 markdown 代码块，不要输出 JSON 之外的任何说明文字。\n"
    "JSON 字段定义：\n"
    "  question: 题干的简短纯文本摘要（不超过 60 字，用于记录，不要抄写复杂 LaTeX）\n"
    "  type: single（单选） | multiple（多选） | judge（判断） | unknown\n"
    "  options: 数组，每项 {\"label\": \"A\", \"text\": \"选项简短纯文本\"}，按图片从上到下顺序\n"
    "  option_count: 图片中实际选项个数（整数，看不清或不是题目时填 0）\n"
    "  answer_letters: 正确答案字母数组，例如 [\"B\"] 或 [\"A\",\"C\"]；无法作答时填 []\n"
    "  answer_text: 正确答案选项简短纯文本数组\n"
    "  confidence: 0 到 1 的小数，表示你对答案正确性的真实把握\n"
    "  reason: 不超过 60 字的中文纯文本判断依据\n"
    "  failure_reason: 能正常作答时填 \"\"；若图片模糊、被遮挡、非选择题、缺信息、看不懂或无法确定答案，必须用中文写清具体原因\n"
    "严格规则：\n"
    "1. 只依据图片内容作答，绝不臆造。所有 JSON 字符串必须使用纯文本数学写法（如 1/2、x<=1、e^(-x)、a!=b），严禁使用单个 LaTeX 反斜杠（如 \\frac、\\leq、\\infty），以免破坏 JSON 转义。\n"
    "2. 若图片模糊/太小/被遮挡看不清、不是题目（如纯讲解 PPT）、缺少题干或选项、或无法推出唯一答案：必须把 confidence 设为低于 0.5，并在 failure_reason 写明具体原因（例如“图片公式模糊看不清”或“仅是知识点PPT没有选项”）。\n"
    "3. 单选题与判断题只能给 1 个字母；多选题按实际正确个数给多个字母。\n"
    "4. 判断题（正确/错误、对/错、T/F、√/×）必须按图片从上到下的选项顺序映射为字母：第 1 个选项填 \"A\"，第 2 个选项填 \"B\"。\n"
    "5. 若图片中选项没有印字母标号，同样按从上到下顺序依次记为 A、B、C、D……\n"
    "6. 严禁输出任何 JSON 之外的内容。"
)

USER_PROMPT_TMPL = (
    "请仔细辨认图片内容、核对所有公式和条件后作答。\n"
    "页面上检测到的选项按钮数量为：{dom_option_count}。请核对图片中的选项数量并与之一致；"
    "若图片里没有题目/选项或数量不一致，请在 failure_reason 和 reason 中明确说明。\n"
    "记住：只输出合法 JSON，字符串内不要出现未转义的反斜杠。"
)

FAILURE_LABELS = {
    "timeout": "模型请求超时",
    "network_error": "网络或连接异常",
    "api_http_error": "模型接口返回 HTTP 错误",
    "api_bad_response": "模型接口响应格式异常",
    "truncated_empty": "推理思考耗尽 token，正文为空",
    "truncated_json": "模型输出写到一半被截断",
    "empty_content": "模型返回空正文",
    "unreadable_or_uncertain": "模型看不懂/看不清题目或无法确定答案",
    "json_parse_error": "模型输出不是合法 JSON",
    "no_answer_in_json": "模型返回了 JSON 但未给出有效选项字母",
    "unknown": "未知识别失败",
}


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
    failure_reason: str = ""
    raw: str = ""
    parsed_ok: bool = True
    error: str = ""
    failure_category: str = ""
    failure_detail: str = ""
    finish_reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    reasoning_tail: str = ""
    attempts_log: list[dict[str, Any]] = field(default_factory=list)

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


def _sanitize_json_escapes(s: str) -> str:
    """修复模型在 JSON 字符串中写入非法 LaTeX 反斜杠（如 \\leq, \\infty, \\alpha）。

    只转义不在合法 JSON 转义集（\" \\ / b f n r t u）中的反斜杠，
    以及 \\u 后面不是 4 位十六进制数的情况。
    """
    return re.sub(
        r'\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})',
        r"\\\\",
        s,
    )


def _loads_relaxed(candidate: str) -> dict:
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError:
        fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
        fixed = _sanitize_json_escapes(fixed)
        obj = json.loads(fixed)
    if not isinstance(obj, dict):
        raise ValueError(f"JSON 根节点不是对象，而是 {type(obj).__name__}")
    return obj


def _extract_json(text: str) -> dict:
    if not text or not text.strip():
        raise ValueError("模型返回为空")
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s).strip()
    try:
        return _loads_relaxed(s)
    except Exception:
        pass
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        candidate = s[i : j + 1]
        try:
            return _loads_relaxed(candidate)
        except Exception as e:
            raise ValueError(f"JSON 解析失败({e}): {candidate[:240]}") from e
    raise ValueError(f"无法从模型输出中定位 JSON 对象: {s[:240]}")


def _regex_fallback_extract(text: str) -> dict | None:
    """当 JSON 因引号未转义或尾部轻微截断导致 json.loads 失败时，尝试按字段正则提取。"""
    if not text or not text.strip():
        return None
    m_ans = re.search(
        r'"(?:answer_letters|answer)"\s*:\s*(\[[^\]]*\]|"[^"]*")',
        text,
        flags=re.DOTALL,
    )
    if not m_ans:
        return None
    raw_ans = m_ans.group(1)
    try:
        ans_val = json.loads(raw_ans)
    except Exception:
        ans_val = re.findall(r"[A-Ha-h]", raw_ans)
    if not ans_val:
        return None

    out: dict[str, Any] = {"answer_letters": ans_val}
    m_conf = re.search(r'"confidence"\s*:\s*([0-9]+(?:\.[0-9]+)?)', text)
    if m_conf:
        out["confidence"] = float(m_conf.group(1))
    m_cnt = re.search(r'"option_count"\s*:\s*(\d+)', text)
    if m_cnt:
        out["option_count"] = int(m_cnt.group(1))
    m_type = re.search(r'"type"\s*:\s*"([^"]+)"', text)
    if m_type:
        out["type"] = m_type.group(1)
    for k in ("question", "reason", "failure_reason"):
        m_str = re.search(rf'"{k}"\s*:\s*"((?:[^"\\]|\\.)*)"', text, flags=re.DOTALL)
        if m_str:
            out[k] = m_str.group(1)
    return out


def _judge_token_to_letter(token: str, options: list[dict], dom_option_count: int) -> str | None:
    """兼容判断题模型输出 正确/错误、对/错、T/F、√/× 时映射到 A/B。"""
    s = token.strip().lower()
    pos = {"对", "正确", "是", "t", "true", "√", "yes", "right"}
    neg = {"错", "错误", "否", "f", "false", "×", "no", "wrong"}
    if s not in pos and s not in neg:
        return None
    # 若 options 里有明确文本，优先按 options 匹配
    for i, o in enumerate(options):
        ot = str(o.get("text", "")).strip().lower()
        lbl = str(o.get("label") or chr(ord("A") + i)).strip().upper()
        if s in pos and any(k in ot for k in ("对", "正确", "√", "true")):
            return lbl
        if s in neg and any(k in ot for k in ("错", "错误", "×", "false")):
            return lbl
    # 常见雨课堂判断题默认第 1 个为对(A)、第 2 个为错(B)
    if dom_option_count == 2 or len(options) == 2:
        return "A" if s in pos else "B"
    return None


def _as_letters(value, options: list[dict] | None = None, dom_option_count: int = 0) -> list[str]:
    # 模型答不出时可能给 None / true / false 之类的占位值，
    # 这些字符串里不能硬抠字母（"None" 会抠出小写 e → 误判成答案 E）
    if value is None or isinstance(value, (bool, int, float)):
        return []
    options = options or []
    if isinstance(value, str):
        s = value.strip()
        if s.lower() in ("", "none", "null", "nan", "unknown", "无", "无法确定", "不知道"):
            return []
        j = _judge_token_to_letter(s, options, dom_option_count)
        if j:
            return [j]
        if s.lower() in ("true", "false"):
            return []
        if re.fullmatch(r"[A-H]{1,6}", s):
            return list(s)
        # 仅匹配独立的选项字母（如 "A", "A,C", "选B", "A、B"），避免从英文单词里乱抠字母
        found = re.findall(r"(?<![A-Za-z])[A-Ha-h](?![A-Za-z])", s)
        return [f.upper() for f in found]
    if isinstance(value, list):
        out: list[str] = []
        for v in value:
            out.extend(_as_letters(v, options=options, dom_option_count=dom_option_count))
        return out
    return []


def _explain_http_status(code: int, body: str) -> str:
    hints = {
        400: "请求参数不被接口接受（如图片格式、模型参数不兼容）",
        401: "API Key 无效或已过期",
        402: "账户余额不足",
        403: "无权限访问该模型或接口",
        404: "base_url 路径不对或模型名不存在",
        413: "题目图片体积过大超出接口限制",
        429: "请求频率超限（限流）或并发配额不足",
        500: "模型服务端内部错误",
        502: "模型网关错误（Bad Gateway）",
        503: "模型服务暂时不可用或过载",
        504: "模型网关响应超时",
    }
    hint = hints.get(code, "模型接口异常")
    snippet = (body or "").strip().replace("\n", " ")[:240]
    return f"HTTP {code}（{hint}）: {snippet}"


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
                raise RuntimeError(_explain_http_status(r.status_code, r.text))
            try:
                data = r.json()
            except Exception as e:
                raise ValueError(f"LLM 返回非 JSON 响应体: {r.text[:240]}") from e
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError) as e:
            raise ValueError(f"LLM 响应结构异常（缺少 choices）: {str(data)[:240]}") from e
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

    def _parse(self, text: str, dom_option_count: int = 0) -> Solution:
        sol = Solution(raw=text)
        used_fallback = False
        try:
            obj = _extract_json(text)
        except Exception as e:
            fb = _regex_fallback_extract(text)
            if fb is not None:
                obj = fb
                used_fallback = True
                self.log.warning("模型 JSON 存在格式瑕疵(%s)，已通过正则兜底提取关键字段", e)
            else:
                sol.parsed_ok = False
                if not (text or "").strip():
                    sol.failure_category = "empty_content"
                    sol.error = "模型返回为空"
                    sol.failure_detail = "模型返回正文为空（未输出任何内容）"
                else:
                    sol.failure_category = "json_parse_error"
                    sol.error = str(e)
                    sol.failure_detail = f"模型输出无法解析为 JSON：{e}"
                return sol

        sol.question = str(obj.get("question", "") or "").strip()
        sol.type = str(obj.get("type", "unknown") or "unknown").strip().lower()
        sol.failure_reason = str(obj.get("failure_reason", "") or "").strip()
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
                    text_v = str(o.get("text") or o.get("content") or o.get("value") or "")
                    parsed_opts.append({"label": label.strip().upper()[:2], "text": text_v})
                else:
                    parsed_opts.append({"label": chr(ord("A") + i), "text": str(o)})
        if parsed_opts:
            parsed_opts.sort(key=lambda o: str(o.get("label", "")))
            sol.options = parsed_opts
        try:
            sol.option_count = int(obj.get("option_count") or len(sol.options) or 0)
        except (TypeError, ValueError):
            sol.option_count = len(sol.options)

        raw_ans = obj.get("answer_letters") if "answer_letters" in obj else obj.get("answer", [])
        sol.answer_letters = _as_letters(
            raw_ans, options=sol.options, dom_option_count=dom_option_count
        )
        at = obj.get("answer_text")
        sol.answer_text = [str(x) for x in at] if isinstance(at, list) else ([str(at)] if at else [])
        try:
            sol.confidence = max(0.0, min(1.0, float(obj.get("confidence", 0))))
        except (TypeError, ValueError):
            sol.confidence = 0.0
        sol.reason = str(obj.get("reason", "") or "").strip()

        if used_fallback and not sol.confidence:
            # 正则兜底未读到置信度时保守给一个略高于 0 的值，由阈值把关
            sol.confidence = 0.5

        if not sol.answer_letters:
            sol.parsed_ok = False
            if sol.failure_reason:
                sol.failure_category = "unreadable_or_uncertain"
                sol.error = f"模型无法作答: {sol.failure_reason}"
                sol.failure_detail = (
                    f"模型明确表示无法作答/看不懂题目：{sol.failure_reason}"
                    + (f"（补充说明：{sol.reason}）" if sol.reason and sol.reason != sol.failure_reason else "")
                )
            elif sol.reason and any(
                k in sol.reason
                for k in ("模糊", "看不清", "遮挡", "无法", "不确定", "不是题", "没有选项", "不完整", "缺少", "看不懂")
            ):
                sol.failure_category = "unreadable_or_uncertain"
                sol.error = f"模型无法作答: {sol.reason}"
                sol.failure_detail = f"模型未能给出答案（疑似看不清或条件不足）：{sol.reason}"
            else:
                sol.failure_category = "no_answer_in_json"
                sol.error = f"JSON 里没有可用答案（原始 answer={raw_ans!r}）"
                sol.failure_detail = (
                    f"模型返回了 JSON 但未给出可用选项字母（原始 answer={raw_ans!r}，"
                    f"option_count={sol.option_count}，reason={sol.reason or '无'}）"
                )
        return sol

    # ---------- 对外 ----------
    async def solve(self, img_path: Path, mime: str, dom_option_count: int = 0) -> Solution:
        """调用视觉模型并解析结果。

        针对推理模型（如 deepseek-flash）做三层保护：
        1. finish_reason=length（无论正文为空还是半截断）自动加大 max_tokens 重试；
        2. JSON 含非法 LaTeX 反斜杠或轻微损坏时自动修复/正则兜底；
        3. 记录每一次尝试的详细诊断信息（超时/HTTP错误/截断/看不懂题/格式错）。
        """
        attempts = 1 + max(0, self.retries) + 2  # 基础重试 + 额外 2 次留给截断扩容
        temp = self.temperature
        max_tokens = self.max_tokens
        last: Solution | None = None
        attempts_log: list[dict[str, Any]] = []

        for i in range(attempts):
            t_req = time.time()
            payload = self._payload(img_path, mime, dom_option_count, temp, max_tokens)
            try:
                resp = await self._call(payload)
            except httpx.TimeoutException as e:
                elapsed_ms = int((time.time() - t_req) * 1000)
                detail = f"第 {i + 1} 次请求超时（超过 {self.timeout:.0f}s，实际耗时 {elapsed_ms}ms）：{e}"
                self.log.warning("调用超时: %s", detail)
                attempts_log.append({
                    "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                    "category": "timeout", "detail": detail,
                })
                last = Solution(
                    parsed_ok=False, error=f"请求超时({self.timeout:.0f}s)",
                    failure_category="timeout", failure_detail=detail,
                )
                continue
            except httpx.HTTPError as e:
                elapsed_ms = int((time.time() - t_req) * 1000)
                detail = f"第 {i + 1} 次网络/连接异常（{type(e).__name__}）：{e}"
                self.log.warning("网络异常: %s", detail)
                attempts_log.append({
                    "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                    "category": "network_error", "detail": detail,
                })
                last = Solution(
                    parsed_ok=False, error=f"网络异常: {type(e).__name__}",
                    failure_category="network_error", failure_detail=detail,
                )
                continue
            except RuntimeError as e:
                elapsed_ms = int((time.time() - t_req) * 1000)
                detail = str(e)
                self.log.warning("接口报错: %s", detail)
                attempts_log.append({
                    "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                    "category": "api_http_error", "detail": detail,
                })
                last = Solution(
                    parsed_ok=False, error=detail[:160],
                    failure_category="api_http_error", failure_detail=detail,
                )
                temp = min(0.4, temp + 0.2)
                continue
            except Exception as e:
                elapsed_ms = int((time.time() - t_req) * 1000)
                detail = f"第 {i + 1} 次响应异常（{type(e).__name__}）：{e}"
                self.log.warning("响应异常: %s", detail)
                attempts_log.append({
                    "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                    "category": "api_bad_response", "detail": detail,
                })
                last = Solution(
                    parsed_ok=False, error=str(e)[:160],
                    failure_category="api_bad_response", failure_detail=detail,
                )
                temp = min(0.4, temp + 0.2)
                continue

            elapsed_ms = int((time.time() - t_req) * 1000)
            content = resp["content"]
            reasoning = resp.get("reasoning") or ""
            reasoning_tail = reasoning[-400:].strip() if reasoning else ""
            finish = resp["finish_reason"]
            usage = resp.get("usage") or {}
            c_tok = usage.get("completion_tokens")
            r_tok = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")

            # 先尝试解析：即使 finish=length，若正文已含可救回字段也能先看看
            sol = self._parse(content, dom_option_count=dom_option_count)
            sol.finish_reason = finish
            sol.usage = usage
            sol.reasoning_tail = reasoning_tail

            if sol.parsed_ok:
                attempts_log.append({
                    "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                    "finish_reason": finish, "completion_tokens": c_tok,
                    "reasoning_tokens": r_tok, "ok": True,
                })
                sol.attempts_log = attempts_log
                self.log.info(
                    "模型第 %d 次成功: %s（耗时 %dms, finish=%s, r_tok=%s）",
                    i + 1, sol.brief(), elapsed_ms, finish or "-", r_tok,
                )
                return sol

            # 情况 1：输出被截断（正文为空 或 JSON 写到一半被截断）→ 加大 max_tokens 重试
            if finish == "length":
                cat = "truncated_empty" if not content.strip() else "truncated_json"
                grown = min(max_tokens * 2, 32768) if (max_tokens and max_tokens > 0) else 8192
                detail = (
                    f"输出被截断（finish_reason=length, max_tokens={max_tokens or '不限'}, "
                    f"completion_tokens={c_tok}, reasoning_tokens={r_tok}, "
                    f"正文长度={len(content)}）"
                )
                if reasoning_tail:
                    detail += f"；思考尾部: {reasoning_tail[-160:]}"
                self.log.warning(
                    "第 %d 次：%s → 用 max_tokens=%d 重试",
                    i + 1, detail, grown,
                )
                attempts_log.append({
                    "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                    "finish_reason": finish, "completion_tokens": c_tok,
                    "reasoning_tokens": r_tok, "category": cat, "detail": detail,
                })
                max_tokens = grown
                sol.failure_category = cat
                sol.error = f"输出被截断（reasoning={r_tok}, completion={c_tok}）"
                sol.failure_detail = detail
                last = sol
                continue

            # 情况 2：正文为空但推理里有完整 JSON 时，兜底捞取
            if not content.strip() and reasoning:
                salvaged = self._salvage(reasoning, dom_option_count=dom_option_count)
                if salvaged is not None:
                    salvaged.finish_reason = finish
                    salvaged.usage = usage
                    salvaged.reasoning_tail = reasoning_tail
                    attempts_log.append({
                        "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                        "finish_reason": finish, "reasoning_tokens": r_tok,
                        "ok": True, "salvaged": True,
                    })
                    salvaged.attempts_log = attempts_log
                    self.log.info(
                        "模型第 %d 次: 从 reasoning 兜底提取成功 %s",
                        i + 1, salvaged.brief(),
                    )
                    return salvaged

            # 情况 3：正文为空且非 length（例如 content_filter / 模型拒答 / 网关异常）
            if not content.strip():
                sol.failure_category = "empty_content"
                if finish == "content_filter":
                    sol.error = "被模型内容安全策略拦截（content_filter）"
                    sol.failure_detail = "模型触发安全过滤（finish_reason=content_filter），未输出正文"
                else:
                    sol.error = f"模型返回空正文（finish_reason={finish or '未知'}）"
                    sol.failure_detail = (
                        f"模型返回空正文（finish_reason={finish or '未知'}, "
                        f"completion_tokens={c_tok}, reasoning_tokens={r_tok}）"
                        + (f"；思考尾部: {reasoning_tail[-160:]}" if reasoning_tail else "")
                    )

            attempts_log.append({
                "attempt": i + 1, "elapsed_ms": elapsed_ms, "max_tokens": max_tokens,
                "finish_reason": finish, "completion_tokens": c_tok,
                "reasoning_tokens": r_tok, "category": sol.failure_category,
                "detail": sol.failure_detail or sol.error,
                "raw_preview": content[:240],
            })
            last = sol
            self.log.warning(
                "第 %d 次识别失败 [%s]: %s（准备重试）",
                i + 1,
                FAILURE_LABELS.get(sol.failure_category, sol.failure_category or "未知"),
                sol.failure_detail or sol.error,
            )
            # 若模型已经明确说"看不懂/图片模糊/不是题"，最多再重试 1 次确认，不必白跑 4 次
            if sol.failure_category == "unreadable_or_uncertain" and i >= 1:
                break
            temp = min(0.4, temp + 0.2)  # 重试时略微升温，换个采样

        res = last or Solution(
            parsed_ok=False,
            error="未知失败",
            failure_category="unknown",
            failure_detail="所有重试均失败且未捕获到具体错误",
        )
        res.attempts_log = attempts_log
        return res

    def _salvage(self, reasoning: str, dom_option_count: int = 0) -> Solution | None:
        """从 reasoning_content 末尾尝试提取完整 JSON（模型有时把答案写在推理里）。"""
        idx = reasoning.rfind("{")
        while idx != -1:
            chunk = reasoning[idx:]
            try:
                sol = self._parse(chunk, dom_option_count=dom_option_count)
                if sol.parsed_ok:
                    return sol
            except Exception:
                pass
            idx = reasoning.rfind("{", 0, idx)
        return None
