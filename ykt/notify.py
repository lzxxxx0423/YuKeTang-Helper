"""通知：Windows 桌面弹窗（无需账号）+ 企业微信/钉钉/通用 webhook。"""

from __future__ import annotations

import threading

import httpx

from .settings import Config


class Notifier:
    def __init__(self, cfg: Config, logger):
        self.cfg = cfg
        self.log = logger
        self.enabled = bool(cfg.get("notify.enabled", True))
        self.kind = str(cfg.get("notify.kind", "wecom")).lower()
        self.url = ""
        self.events = cfg.get("notify.events", {}) or {}
        self.timeout = float(cfg.get("notify.timeout_seconds", 10))
        self.desktop = bool(cfg.get("notify.desktop", True))
        self.desktop_mode = str(cfg.get("notify.desktop_mode", "popup")).lower()
        self._popup_slot = 0
        import re as _re

        url = str(cfg.get("notify.webhook_url", "") or "").strip()
        if not url or "REPLACE_ME" in url or not _re.match(r"^https?://", url):
            url = ""
        self.url = url
        if self.enabled and not self.url:
            self.log.warning("webhook_url 未配置 → 只用桌面通知")
            self.enabled = False

    def event_on(self, name: str) -> bool:
        return bool(self.events.get(name, True))

    # ---------- Windows 桌面通知 ----------
    def _notify_desktop(self, title: str, lines: list[str]) -> None:
        body = " | ".join(str(x) for x in lines)[:220]
        if self.desktop_mode == "toast":
            self._toast(title, body)
        else:
            self._popup(title, " | ".join(str(x) for x in lines))

    def _popup(self, title: str, body: str, seconds: int = 6) -> None:
        """右下角自绘弹窗：不依赖系统通知设置，一定能显示。尺寸可在 config 里调。"""
        w = int(self.cfg.get("notify.popup_width", 340))
        h = int(self.cfg.get("notify.popup_height", 112))
        seconds = int(self.cfg.get("notify.popup_seconds", seconds))
        self._popup_slot = (self._popup_slot % 3) + 1
        offset = (self._popup_slot - 1) * (h + 8)

        def run() -> None:
            try:
                import tkinter as tk
            except Exception as e:
                self.log.debug("tkinter 不可用: %s", e)
                self._toast(title, body)
                return
            try:
                root = tk.Tk()
            except Exception as e:
                self.log.debug("Tk 初始化失败: %s", e)
                self._toast(title, body)
                return
            root.overrideredirect(True)
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            root.geometry(f"{w}x{h}+{sw - w - 20}+{sh - h - 84 - offset}")
            root.configure(bg="#1b1f27")
            tk.Frame(root, bg="#4c8dff", width=4).pack(side="left", fill="y")
            wrap = tk.Frame(root, bg="#1b1f27")
            wrap.pack(side="left", fill="both", expand=True, padx=(9, 9), pady=(7, 5))
            tk.Label(wrap, text=title[:40], bg="#1b1f27", fg="#e6e8ee",
                     font=("Microsoft YaHei", 10, "bold"), anchor="w", justify="left",
                     wraplength=w - 26).pack(fill="x")
            tk.Label(wrap, text=body[:120], bg="#1b1f27", fg="#9fb0cc",
                     font=("Microsoft YaHei", 8), anchor="w", justify="left",
                     wraplength=w - 26).pack(fill="x", pady=(3, 0))

            def close() -> None:
                try:
                    root.destroy()
                except Exception:
                    pass
                self._popup_slot = max(0, self._popup_slot - 1)

            root.after(int(seconds * 1000), close)
            for widget in (root, wrap):
                widget.bind("<Button-1>", lambda _e: close())
            try:
                root.mainloop()
            except Exception:
                pass

        threading.Thread(target=run, daemon=True, name="popup").start()

    def _toast(self, title: str, body: str) -> None:
        """系统通知（可选）：某些机器上被通知设置或 AppID 限制吞掉。"""

        def run() -> None:
            try:
                from winotify import Notification

                Notification(
                    app_id="长江雨课堂助手",
                    title=title[:60],
                    msg=body[:220],
                    duration="long" if len(body) > 80 else "short",
                ).show()
            except Exception as e:
                try:
                    self._ps_toast(title, body)
                except Exception:
                    self.log.debug("桌面通知失败: %s", e)

        threading.Thread(target=run, daemon=True, name="toast").start()

    @staticmethod
    def _ps_toast(title: str, body: str) -> None:
        """winotify 不可用时的兜底：直接调 WinRT。"""
        import base64
        import subprocess

        t = base64.b64encode(title.encode("utf-8")).decode()
        b = base64.b64encode(body[:200].encode("utf-8")).decode()
        script = (
            "$ErrorActionPreference='Stop';"
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
            " ContentType=WindowsRuntime] | Out-Null;"
            "$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + t + "'));"
            "$b=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + b + "'));"
            "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
            "$x.GetElementsByTagName('text')[0].AppendChild($x.CreateTextNode($t)) | Out-Null;"
            "$x.GetElementsByTagName('text')[1].AppendChild($x.CreateTextNode($b)) | Out-Null;"
            "$n=[Windows.UI.Notifications.ToastNotification]::new($x);"
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
            "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe')"
            ".Show($n);"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=15,
        )

    # ---------- 对外 ----------
    def send(self, event: str, title: str, lines: list[str]) -> None:
        if not self.event_on(event):
            return
        if self.desktop:
            self._notify_desktop(title, lines)
        text = "\n".join([f"**{title}**", *lines])
        if not self.enabled:
            self.log.info("[notify:%s] %s | %s", event, title, " / ".join(lines))
            return
        try:
            if self.kind == "dingtalk":
                payload = {"msgtype": "markdown", "markdown": {"title": title, "text": text}}
            elif self.kind == "generic":
                payload = {"event": event, "title": title, "lines": lines, "text": text}
            else:  # wecom
                payload = {"msgtype": "markdown", "markdown": {"content": text}}
        except Exception as e:  # 通知失败绝不能打断主流程
            self.log.warning("webhook 组包失败(%s): %s", event, e)
            return
        # 同步 httpx 放到后台线程：send() 常被 asyncio 事件循环调用，
        # webhook 卡住（最多 timeout 秒）会冻结监听循环、可能漏题。
        threading.Thread(
            target=self._post, args=(event, payload), daemon=True, name="webhook",
        ).start()

    def _post(self, event: str, payload: dict) -> None:
        try:
            with httpx.Client(timeout=self.timeout) as c:
                r = c.post(self.url, json=payload)
                if r.status_code >= 300:
                    self.log.warning("webhook %s → HTTP %s %s", event, r.status_code, r.text[:200])
        except Exception as e:  # 通知失败绝不能打断主流程
            self.log.warning("webhook 发送失败(%s): %s", event, e)
