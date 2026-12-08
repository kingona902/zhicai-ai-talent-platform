# -*- coding: utf-8 -*-
"""CI 冒烟：熔断 / 重试分类 / Embedding·Rerank 配置探测（无外部依赖）。

可用标准库运行：
  cd backend && PYTHONPATH=. python -m unittest tests.test_ci_smoke -v
"""

from __future__ import annotations

import asyncio
import unittest

from app.core.limiter import (
    CircuitOpenError,
    circuit_registry,
    is_circuit_open_error,
    is_retryable_error,
    retry_backoff,
)


class _Resp:
    def __init__(self, code: int) -> None:
        self.status_code = code


class HTTPStatusError(Exception):
    """模拟 httpx.HTTPStatusError。"""

    def __init__(self, code: int) -> None:
        self.response = _Resp(code)


HTTPStatusError.__module__ = "httpx"


class ResilienceTests(unittest.TestCase):
    def test_retryable_status_codes(self) -> None:
        self.assertTrue(is_retryable_error(HTTPStatusError(429)))
        self.assertTrue(is_retryable_error(HTTPStatusError(503)))
        self.assertFalse(is_retryable_error(HTTPStatusError(401)))
        self.assertFalse(is_retryable_error(HTTPStatusError(404)))

    def test_circuit_open_not_retryable(self) -> None:
        exc = CircuitOpenError("llm open")
        self.assertTrue(is_circuit_open_error(exc))
        self.assertFalse(is_retryable_error(exc))

    def test_retry_backoff_sleeps(self) -> None:
        async def _run() -> None:
            t0 = asyncio.get_running_loop().time()
            await retry_backoff(0, base=0.05, cap=0.1, jitter=0.01)
            self.assertGreaterEqual(asyncio.get_running_loop().time() - t0, 0.04)

        asyncio.run(_run())

    def test_circuit_registry_call_success(self) -> None:
        async def _run() -> None:
            async def _ok() -> int:
                return 7

            self.assertEqual(await circuit_registry.call("ci-smoke", _ok), 7)
            snap = {s["name"]: s for s in circuit_registry.snapshot()}
            self.assertIn("ci-smoke", snap)
            self.assertEqual(snap["ci-smoke"]["state"], "closed")

        asyncio.run(_run())


class AiConfigTests(unittest.TestCase):
    def test_embedding_local_fallback(self) -> None:
        from app.ai.embeddings import embedding_configured, embedding_model_name, hash_embed

        self.assertFalse(embedding_configured())
        self.assertIn("local-semantic-hash", embedding_model_name())
        vec = hash_embed("机器学习与深度学习")
        self.assertEqual(len(vec), 512)
        self.assertLess(abs(sum(x * x for x in vec) - 1.0), 1e-5)

    def test_rerank_off_without_key(self) -> None:
        from app.ai.rerank import rerank_configured

        self.assertFalse(rerank_configured())

    def test_llm_module_importable(self) -> None:
        from app.ai.llm import FALLBACK_CHAIN, llm_configured

        self.assertIn("local", FALLBACK_CHAIN["fast"])
        self.assertIsInstance(llm_configured(), bool)


if __name__ == "__main__":
    unittest.main()
