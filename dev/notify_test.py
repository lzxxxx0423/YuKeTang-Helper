"""发两条桌面通知，用于验证弹窗效果。"""

from __future__ import annotations

import logging
import time

from ykt import settings
from ykt.notify import Notifier

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")

n = Notifier(settings.load("config.yaml"), logging.getLogger("t"))
print(f"desktop={n.desktop} mode={n.desktop_mode} webhook={n.enabled}")

n.send("submitted", "已自动提交", [
    "题干: 将一枚硬币相互独立投了两次，A₁={第一次出现正面}…",
    "答案: C   置信度 0.97   用时 14.4s",
])
time.sleep(1.5)
n.send("low_confidence", "低置信度 · 已跳过提交", [
    "题干: 若A与B是两个概率不为零的互不相容事件…",
    "模型答案: B   置信度 0.62（阈值 0.85）",
])
print("两条已发出，保持窗口 12 秒")
time.sleep(12)
print("done")
