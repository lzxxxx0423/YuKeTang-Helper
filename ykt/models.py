"""模型预设与多模态校验。

让用户自由选择国内/国外的 OpenAI 兼容端点，但必须是可以读图的多模态模型。
两道校验：
1. 静态分类：内置已知多模态/纯文本模型名单 + 名称启发式；
2. 在线校验：发一张极小的测试图，看端点是否真的接受图片输入。
"""

from __future__ import annotations

import base64

import httpx

# 各厂商的 OpenAI 兼容端点与已知模型名单（2026-11 整理，可按需扩充）
PROVIDERS: dict[str, dict] = {
    "deepseek": {
        "name": "DeepSeek（深度求索）",
        "base_url": "https://api.deepseek.com/v1",
        "vision": ["deepseek-flash", "deepseek-vl2", "deepseek-vl2-small"],
        "text": ["deepseek-chat", "deepseek-reasoner"],
    },
    "qwen": {
        "name": "阿里 · 通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "vision": ["qwen-vl-max", "qwen-vl-plus", "qwen2.5-vl-72b-instruct",
                   "qwen2.5-vl-32b-instruct", "qwen3-vl-plus", "qwen3-vl-flash"],
        "text": ["qwen-turbo", "qwen-plus", "qwen-max", "qwen3-32b"],
    },
    "zhipu": {
        "name": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "vision": ["glm-4v", "glm-4v-plus", "glm-4v-flash", "glm-4.5v"],
        "text": ["glm-4-air", "glm-4-flash", "glm-4-plus", "glm-4.5"],
    },
    "moonshot": {
        "name": "月之暗面 Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "vision": ["moonshot-v1-8k-vision-preview", "moonshot-v1-32k-vision-preview",
                   "moonshot-v1-128k-vision-preview", "kimi-latest"],
        "text": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
    },
    "doubao": {
        "name": "字节 · 豆包",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "vision": ["doubao-vision-pro-32k", "doubao-vision-lite-32k",
                   "doubao-1.5-vision-pro-32k"],
        "text": ["doubao-pro-32k", "doubao-lite-32k"],
    },
    "openai": {
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "vision": ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini",
                   "gpt-4.1-nano", "gpt-4-turbo", "o4-mini"],
        "text": ["gpt-3.5-turbo"],
    },
    "gemini": {
        "name": "Google Gemini（OpenAI 兼容端点）",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "vision": ["gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-pro",
                   "gemini-1.5-pro", "gemini-1.5-flash"],
        "text": [],
    },
    "openrouter": {
        "name": "OpenRouter（聚合，模型名形如 openai/gpt-4o）",
        "base_url": "https://openrouter.ai/api/v1",
        "vision": [],   # 模型太多，走启发式 + 在线校验
        "text": [],
    },
    "custom": {
        "name": "自定义（任何 OpenAI 兼容端点）",
        "base_url": "",
        "vision": [],
        "text": [],
    },
}

# 名字里带这些关键词的，基本可以肯定是多模态
_VISION_HINTS = ("vl", "vision", "4o", "4.1", "gemini", "claude", "pixtral",
                 "qvq", "internvl", "minicpm-v", "llava")
# 名字里带这些关键词且不带多模态关键词的，基本可以肯定是纯文本
_TEXT_HINTS = ("gpt-3.5", "deepseek-chat", "deepseek-reasoner", "qwen-turbo",
               "glm-4-air", "ernie-speed")


def classify_model(model: str) -> tuple[str, str]:
    """返回 (类别, 说明)。类别: vision | text | unknown。"""
    m = (model or "").strip().lower()
    if not m:
        return "unknown", "模型名为空"
    for prov in PROVIDERS.values():
        if m in (x.lower() for x in prov["vision"]):
            return "vision", f"{prov['name']} 已知多模态模型"
        if m in (x.lower() for x in prov["text"]):
            return "text", f"{prov['name']} 已知纯文本模型，不能读图"
    # OpenRouter 等形式 "openai/gpt-4o"：取斜杠后一段再试一次
    tail = m.rsplit("/", 1)[-1]
    if tail != m:
        for prov in PROVIDERS.values():
            if tail in (x.lower() for x in prov["vision"]):
                return "vision", f"已知多模态模型（{tail}）"
            if tail in (x.lower() for x in prov["text"]):
                return "text", f"已知纯文本模型（{tail}），不能读图"
    if any(k in m for k in _VISION_HINTS):
        return "unknown", "名字像多模态模型，但不在内置名单里，建议点「测试多模态」确认"
    if any(k in m for k in _TEXT_HINTS):
        return "text", "名字像纯文本模型，不能读图"
    return "unknown", "不在内置名单里，需在线验证是否支持图片输入"


# 8x8 纯白 PNG（在线校验用，够小，只验证端点收不收图片）
_TEST_IMAGE_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAGklEQVR4nGP8//8/AzGA"
    "ijhUNBAOoBEQAGYCBAMBbnsBAAAAAElFTkSuQmCC"
)


async def test_vision_support(base_url: str, api_key: str, model: str,
                              timeout: float = 30.0) -> tuple[bool, str]:
    """发一张小测试图，验证端点 + 模型真的支持图片输入。"""
    payload = {
        "model": model,
        "temperature": 0,
        "max_tokens": 16,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:image/png;base64,{_TEST_IMAGE_B64}"}},
                {"type": "text", "text": "只回复两个字：正常"},
            ],
        }],
    }
    headers = {"Authorization": f"Bearer {api_key}",
               "Content-Type": "application/json"}
    url = base_url.rstrip("/") + "/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.post(url, json=payload, headers=headers)
    except Exception as e:
        return False, f"请求失败: {e}"
    if r.status_code >= 300:
        body = r.text[:300]
        low = body.lower()
        if any(k in low for k in ("image", "vision", "multimodal", "not support",
                                  "invalid image", "does not support")):
            return False, f"模型拒绝图片输入（疑似非多模态）: {body}"
        return False, f"HTTP {r.status_code}: {body}"
    try:
        choice = r.json()["choices"][0]
        content = str((choice.get("message") or {}).get("content") or "")
    except Exception:
        return False, f"响应结构异常: {r.text[:200]}"
    if not content.strip() and str(choice.get("finish_reason")) == "length":
        # 端点正常返回了，只是 16 token 预算被推理过程吃光：
        # 图片确实被接受了（否则报 4xx），按支持处理
        return True, "端点接受了图片（输出被测试预算截断属正常现象），多模态校验通过"
    return True, "端点接受图片输入，多模态校验通过"


def provider_summary() -> list[dict]:
    """给面板用的厂商/模型清单。"""
    return [{"key": k, "name": v["name"], "base_url": v["base_url"],
             "vision": v["vision"]} for k, v in PROVIDERS.items()]
