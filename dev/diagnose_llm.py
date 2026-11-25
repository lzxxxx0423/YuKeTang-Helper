"""直接打一次 DeepSeek，把完整响应结构打出来，看 content 为什么是空。"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import httpx
import yaml

CFG = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8"))
LLM = CFG["llm"]
IMG = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/20261124-163218-q/question.jpg")

SYSTEM = (
    "你是一个做题引擎。用户会给你一张题目截图，图片里包含题干和若干选项。\n"
    "严格只输出一个 JSON 对象，不要输出 markdown 代码块、不要解释。\n"
    "字段：question / type / options / option_count / answer_letters / answer_text / "
    "confidence / reason"
)


def call(max_tokens: int, temperature: float, label: str) -> None:
    b64 = base64.b64encode(IMG.read_bytes()).decode()
    payload = {
        "model": LLM["model"],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": [
                    {"type": "image_url",
                     "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    {"type": "text", "text": "请解析这张题目图片并给出答案，只输出 JSON。"},
                ],
            },
        ],
    }
    print(f"\n=== {label} (max_tokens={max_tokens}, temp={temperature}) ===")
    with httpx.Client(timeout=120) as c:
        r = c.post(
            LLM["base_url"].rstrip("/") + "/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {LLM['api_key']}",
                     "Content-Type": "application/json"},
        )
    print("HTTP", r.status_code)
    try:
        data = r.json()
    except Exception:
        print("非 JSON 响应:", r.text[:500])
        return
    print(json.dumps(data, ensure_ascii=False, indent=1)[:3000])


if __name__ == "__main__":
    print("图片:", IMG, IMG.stat().st_size, "bytes")
    print("模型:", LLM["model"], "| base_url:", LLM["base_url"])
    call(int(LLM.get("max_tokens", 800)), 0.0, "当前配置")
    call(3000, 0.0, "加大 max_tokens")
