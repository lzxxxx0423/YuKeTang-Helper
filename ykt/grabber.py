"""题目抓取：优先取 img.src 原图，失败退回元素截图；并下载留证截图。"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from pathlib import Path

import httpx

IMAGE_EXT_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
}


@dataclass
class Grabbed:
    path: Path
    mime: str
    source_url: str
    sha256: str
    width: int = 0
    height: int = 0
    via: str = "src"  # src | screenshot

    @property
    def bytes(self) -> bytes:
        return self.path.read_bytes()


def _ext_for(mime: str, fallback: str = ".png") -> str:
    return IMAGE_EXT_BY_MIME.get((mime or "").split(";")[0].strip().lower(), fallback)


MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024  # 题目图不可能超过 8MB，防恶意页面塞超大响应


async def _download(context, url: str) -> tuple[bytes, str]:
    """用浏览器上下文下载（自动带 cookie），失败再用裸 httpx。

    只允许 http(s)：data: 走 grab_src 的分支，file:// 之类一律拒绝——
    页面驱动的 img.src 不能成为读本地文件/特殊 scheme 的通道。
    """
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"拒绝下载非 http(s) 来源: {url[:60]}")
    try:
        resp = await context.request.get(url, timeout=20000)
        if resp.ok:
            body = await resp.body()
            if body:
                if len(body) > MAX_DOWNLOAD_BYTES:
                    raise ValueError(f"下载超限（>{MAX_DOWNLOAD_BYTES // 1024 // 1024}MB）")
                return body, resp.headers.get("content-type", "") or ""
    except ValueError:
        raise
    except Exception:
        pass
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as c:
        r = await c.get(url)
        r.raise_for_status()
        if len(r.content) > MAX_DOWNLOAD_BYTES:
            raise ValueError(f"下载超限（>{MAX_DOWNLOAD_BYTES // 1024 // 1024}MB）")
        return r.content, r.headers.get("content-type", "")


async def grab_src(context, src: str, run_dir: Path) -> Grabbed:
    if src.startswith("data:"):
        header, _, data = src.partition(",")
        mime = header[5:].split(";")[0] or "image/png"
        raw = base64.b64decode(data)
    else:
        raw, mime = await _download(context, src)
        mime = mime or "image/png"
    digest = hashlib.sha256(raw).hexdigest()
    path = run_dir / f"question{_ext_for(mime)}"
    path.write_bytes(raw)
    return Grabbed(path=path, mime=mime, source_url=src, sha256=digest, via="src")


async def grab_screenshot(page, selector: str, run_dir: Path) -> Grabbed:
    """src 搞不到时，对题目容器做元素截图。"""
    images = page.locator(selector)
    n = await images.count()
    if n == 0:
        raise RuntimeError("页面里找不到题目图片元素")
    el = images.nth(n - 1)  # 最新的那张
    raw = await el.screenshot(type="png")
    digest = hashlib.sha256(raw).hexdigest()
    path = run_dir / "question.png"
    path.write_bytes(raw)
    box = await el.bounding_box() or {}
    return Grabbed(
        path=path,
        mime="image/png",
        source_url=f"element-screenshot:{selector}",
        sha256=digest,
        width=int(box.get("width") or 0),
        height=int(box.get("height") or 0),
        via="screenshot",
    )


async def grab_page_evidence(page, run_dir: Path) -> Path | None:
    """整页截图留证，不参与识别。"""
    try:
        path = run_dir / "evidence-page.png"
        await page.screenshot(path=str(path), full_page=False)
        return path
    except Exception:
        return None


async def collect_sources(page, selectors: list[str]) -> tuple[str, list[str]]:
    """降级链：从上到下试，第一条有命中的就用（与配置注释一致）。

    不要改成"取命中数量最多的"——更宽的选择器可能把时间轴缩略图等
    无关图片一起抓回来，数量多反而是错的。
    """
    for sel in selectors:
        try:
            srcs = await page.eval_on_selector_all(
                sel,
                "els => els.map(e => e.currentSrc || e.src || e.getAttribute('data-src') || '')",
            )
        except Exception:
            continue
        srcs = [s for s in srcs if s]
        if srcs:
            return sel, srcs
    return "", []
