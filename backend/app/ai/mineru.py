# -*- coding: utf-8 -*-
"""MinerU 文档解析客户端（方案 C：PDF/扫描件版面解析）。

支持两种部署形态，按 ``MINERU_BASE_URL`` 自动识别
------------------------------------------------
**① 官方云 mineru.net（异步任务制）** —— 主机含 ``mineru.net`` 时启用：

    1. POST {host}/api/v4/file-urls/batch        申请预签名上传地址
       → {"data": {"batch_id": "...", "file_urls": ["https://...put..."]}}
    2. PUT  文件字节 → file_urls[0]              （不能带任何鉴权/Content-Type 头）
    3. GET  {host}/api/v4/extract-results/batch/{batch_id}   轮询
       → extract_result[0].state: waiting-file / running / done / failed
    4. done 后下载 full_zip_url（zip 内含 *.md 解析结果）

**② 自建服务（同步 multipart）** —— 其他地址时按端点探测：
``/file_parse``、``/parse``、``/v1/file_parse``、``/v1/parse``，
响应字段按 ``markdown → text → content → md_content`` 顺序探测。

失败绝不抛异常：返回 ``engine=mineru_failed``，由调用方降级本地解析。
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from typing import Any, Dict, Optional

logger = logging.getLogger("app.ai.mineru")

#: 自建服务的同步端点候选（按顺序尝试）
_SYNC_PATHS = ["/file_parse", "/parse", "/v1/file_parse", "/v1/parse"]

#: 响应里可能承载正文的字段
_TEXT_FIELDS = ["markdown", "text", "content", "md_content"]

#: 官方云轮询间隔（秒）
_POLL_INTERVAL = 4.0

#: 单次请求最大重试次数（mineru.net / CDN 偶发连接重置）
_MAX_RETRIES = 5


async def _retry_request(
    client: Any,
    method: str,
    url: str,
    *,
    max_retries: Optional[int] = None,
    base_wait: float = 1.0,
    max_wait: float = 10.0,
    **kw: Any,
) -> Any:
    """带指数退避的重试请求。

    背景：mineru.net 与 cdn-mineru 从国内访问偶发 ``ConnectError``
    （连接重置 / TLS 抖动），单次失败不代表任务失败，必须重试。
    CDN 下载链路更不稳定，调用方可传更大的 ``max_retries`` 与 ``max_wait``。
    """
    import asyncio

    import httpx

    retries = int(max_retries if max_retries is not None else _MAX_RETRIES)
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            r = await client.request(method, url, **kw)
            return r
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            last = exc
            wait = min(base_wait * (2 ** attempt), max_wait)
            logger.info("MinerU 请求 %s 失败（%s），%.1fs 后重试 %d/%d",
                        url, type(exc).__name__, wait, attempt + 1, retries)
            await asyncio.sleep(wait)
    raise last or RuntimeError("retry exhausted")


def is_configured() -> bool:
    """是否配置了 MinerU 服务。"""
    from app.core.config import settings

    return bool(getattr(settings, "MINERU_BASE_URL", ""))


def _host() -> str:
    """从 MINERU_BASE_URL 提取协议+主机（去掉用户填的路径尾巴）。"""
    from app.core.config import settings

    base = str(getattr(settings, "MINERU_BASE_URL", "") or "").strip().rstrip("/")
    m = re.match(r"(https?://[^/]+)", base)
    return m.group(1) if m else base


def _is_official() -> bool:
    return "mineru.net" in _host()


def _clean_markdown(md: str) -> str:
    """清洗 MinerU 输出：去图片占位、HTML 注释、压缩空行。"""
    if not md:
        return ""
    text = md.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return text.strip()


def _extract_text(body: Any) -> str:
    """从响应体里探测正文字段（同步形态用）。"""
    if isinstance(body, str):
        return body
    if not isinstance(body, dict):
        return ""
    for field in _TEXT_FIELDS:
        v = body.get(field)
        if isinstance(v, str) and v.strip():
            return v
    for key in ("result", "data", "output"):
        nested = body.get(key)
        if isinstance(nested, (dict, str, list)):
            found = _extract_text(nested)
            if found:
                return found
    return ""


# ---------------------------------------------------------------------------
# 官方云：batch 三段式（申请上传地址 → PUT → 轮询 → 下载 zip）
# ---------------------------------------------------------------------------
async def _parse_official(raw: bytes, filename: str, timeout: float) -> Dict[str, Any]:
    import asyncio
    import time

    import httpx

    from app.core.config import settings

    host = _host()
    key = str(getattr(settings, "MINERU_API_KEY", "") or "")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=60) as client:
        # ① 申请预签名上传地址
        try:
            r = await _retry_request(
                client, "POST", f"{host}/api/v4/file-urls/batch",
                headers=headers,
                json={
                    "enable_formula": True,
                    "enable_table": True,
                    "language": "ch",
                    "files": [{"name": filename, "is_ocr": True}],
                },
            )
            r.raise_for_status()
            payload = r.json()
            if payload.get("code") not in (0, None):
                return {"text": "", "engine": "mineru_failed",
                        "error": f"申请上传地址被拒：{str(payload)[:200]}"}
            data = payload.get("data") or {}
            batch_id = data.get("batch_id") or ""
            put_url = (data.get("file_urls") or [""])[0]
            if not batch_id or not put_url:
                return {"text": "", "engine": "mineru_failed",
                        "error": f"响应缺少 batch_id/file_urls：{str(payload)[:200]}"}
        except Exception as exc:  # noqa: BLE001
            return {"text": "", "engine": "mineru_failed",
                    "error": f"file-urls/batch → {type(exc).__name__}: {str(exc)[:160]}"}

        # ② PUT 文件字节（预签名地址：不能带鉴权头/Content-Type，否则签名校验失败）
        try:
            up = await _retry_request(client, "PUT", put_url, content=raw, headers={})
            if up.status_code >= 300:
                return {"text": "", "engine": "mineru_failed",
                        "error": f"上传失败 HTTP {up.status_code}"}
        except Exception as exc:  # noqa: BLE001
            return {"text": "", "engine": "mineru_failed",
                    "error": f"PUT 上传 → {type(exc).__name__}: {str(exc)[:160]}"}

        # ③ 轮询 batch 结果
        deadline = time.monotonic() + timeout
        state = ""
        zip_url = ""
        err_msg = ""
        while time.monotonic() < deadline:
            await asyncio.sleep(_POLL_INTERVAL)
            try:
                r = await _retry_request(
                    client, "GET", f"{host}/api/v4/extract-results/batch/{batch_id}",
                    headers=headers,
                )
                r.raise_for_status()
                results = ((r.json() or {}).get("data") or {}).get("extract_result") or []
                if not results:
                    continue
                first = results[0]
                state = str(first.get("state") or "")
                zip_url = str(first.get("full_zip_url") or "")
                err_msg = str(first.get("err_msg") or "")
                if state == "done" and zip_url:
                    break
                if state == "failed" or err_msg:
                    return {"text": "", "engine": "mineru_failed",
                            "error": f"解析失败：{err_msg or state}"}
            except Exception as exc:  # noqa: BLE001
                logger.info("MinerU 轮询异常（继续重试）：%s", exc)
        else:
            return {"text": "", "engine": "mineru_failed",
                    "error": f"轮询超时（{int(timeout)}s），最后状态 {state or '未知'}"}

        # ④ 下载 zip，取 *.md
        # 注意：CDN 域名在部分网络环境下对 **异步** httpx 会抛
        # `SSL: UNEXPECTED_EOF_WHILE_READING`（异步 TLS 栈与 CDN 的兼容问题），
        # 而同步 httpx 稳定可下。故此处用同步客户端 + 线程池包装。
        try:
            content = await asyncio.to_thread(_download_sync, zip_url)
            import io
            import zipfile

            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                md_names = [n for n in zf.namelist() if n.lower().endswith(".md")]
                md_names.sort(key=lambda n: (not n.endswith("full.md"), -zf.getinfo(n).file_size))
                if not md_names:
                    return {"text": "", "engine": "mineru_failed", "error": "zip 内无 markdown 文件"}
                md = zf.read(md_names[0]).decode("utf-8", "ignore")
            return {"text": _clean_markdown(md), "engine": "mineru_official",
                    "batch_id": batch_id, "md_file": md_names[0]}
        except Exception as exc:  # noqa: BLE001
            return {"text": "", "engine": "mineru_failed",
                    "error": f"下载结果 → {type(exc).__name__}: {str(exc)[:160]}"}


def _download_sync(url: str, *, retries: int = 5, wait: float = 3.0) -> bytes:
    """同步下载（线程池内调用）。

    为什么不用异步：本环境的异步 httpx 对 CDN 域名会抛
    ``SSL: UNEXPECTED_EOF_WHILE_READING``，同步 httpx 则正常。
    """
    import time

    import httpx

    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=60, follow_redirects=True) as c:
                r = c.get(url)
                r.raise_for_status()
                return r.content
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries - 1:
                time.sleep(wait * (attempt + 1))
    raise last or RuntimeError("download failed")

# ---------------------------------------------------------------------------
# 自建服务：同步 multipart（保留原有探测逻辑）
# ---------------------------------------------------------------------------
async def _parse_selfhosted(raw: bytes, filename: str, timeout: float) -> Dict[str, Any]:
    import time

    import httpx

    from app.core.config import settings

    base = str(getattr(settings, "MINERU_BASE_URL", "") or "").rstrip("/")
    key = str(getattr(settings, "MINERU_API_KEY", "") or "")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    started = time.perf_counter()
    last_error = ""

    async with httpx.AsyncClient(timeout=timeout) as client:
        for path in _SYNC_PATHS:
            url = f"{base}{path}"
            try:
                resp = await client.post(
                    url, files={"file": (filename, raw, "application/pdf")}, headers=headers,
                )
                if resp.status_code == 404:
                    last_error = f"{path} → 404"
                    continue
                resp.raise_for_status()
                text = _clean_markdown(_extract_text(resp.json()))
                if text:
                    return {"text": text, "engine": "mineru_selfhosted",
                            "latency_ms": int((time.perf_counter() - started) * 1000),
                            "endpoint": path}
                last_error = f"{path} → 响应中无正文字段"
            except Exception as exc:  # noqa: BLE001
                last_error = f"{path} → {type(exc).__name__}: {str(exc)[:120]}"

    return {"text": "", "engine": "mineru_failed", "error": last_error or "所有端点均失败"}


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------
async def parse_pdf(
    raw: bytes,
    filename: str = "document.pdf",
    *,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """解析 PDF/图片，返回 ``{text, engine, ...}``；失败不抛异常。"""
    import time

    from app.core.config import settings

    if not is_configured():
        return {"text": "", "engine": "mineru_not_configured", "error": "MINERU_BASE_URL 未配置"}
    if timeout is None:
        timeout = float(getattr(settings, "MINERU_TIMEOUT", 300) or 300)

    t0 = time.perf_counter()
    result = await (_parse_official(raw, filename, timeout)
                    if _is_official() else _parse_selfhosted(raw, filename, timeout))
    result.setdefault("latency_ms", int((time.perf_counter() - t0) * 1000))
    return result


async def health() -> Dict[str, Any]:
    """MinerU 连通性信息（供 /ops/system 使用）。"""
    if not is_configured():
        return {"mode": "local_fallback", "configured": False}
    return {
        "mode": "mineru_official" if _is_official() else "mineru_selfhosted",
        "configured": True,
        "host": _host(),
        "timeout": _timeout(),
    }


def _timeout() -> int:
    from app.core.config import settings

    return int(getattr(settings, "MINERU_TIMEOUT", 300) or 300)


__all__ = ["parse_pdf", "is_configured", "health"]
