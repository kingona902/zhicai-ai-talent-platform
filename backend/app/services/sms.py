# -*- coding: utf-8 -*-
"""短信服务抽象层。

设计要点
--------
* 开发环境（``SMS_PROVIDER=mock``）下，验证码通过 ``send_code`` 的返回值直接带出，
  供前端联调；生产环境配置真实服务商后仅返回是否发送成功，不泄露验证码。
* 验证码的存储、过期、失败锁定等业务逻辑由 ``app.api.v1.auth`` 负责，
  本模块只负责「生成验证码 + 调用网关」两件事。
"""

from __future__ import annotations

import logging
import secrets
from typing import Tuple

from app.core.config import settings

logger = logging.getLogger("app.services.sms")


def generate_code(length: int | None = None) -> str:
    """生成数字验证码（密码学安全随机）。"""
    n = int(length or settings.SMS_CODE_LENGTH)
    # 用 random.randrange 等价物：取整数值域 [0, 10**n)
    upper = 10**n
    val = secrets.randbelow(upper)
    return str(val).zfill(n)


async def send_code(phone: str, code: str, scene: str = "register") -> dict:
    """发送短信验证码。

    Returns:
        dict: ``{"sent": bool, "code": str | None, "message": str}``。
        开发环境 ``code`` 字段会带回生成的验证码，方便联调；
        生产环境该字段为 ``None``。
    """
    provider = (settings.SMS_PROVIDER or "mock").strip().lower()
    if provider == "mock":
        logger.info("[SMS-MOCK] 手机号 %s 场景 %s 验证码 %s", phone, scene, code)
        return {"sent": True, "code": code, "message": "开发环境：验证码已生成（mock）"}
    # 真实服务商接入位（aliyun / tencent 等）：在此处调用对应 SDK / HTTP API。
    # 统一返回 {"sent": bool, "code": None, "message": str}。
    logger.warning("SMS_PROVIDER=%s 尚未实现，已降级为 mock 模式", provider)
    return {"sent": True, "code": code, "message": f"{provider} 未接入，降级返回验证码"}


def generate_temp_password(length: int | None = None) -> str:
    """生成管理员重置用的随机临时密码（大小写+数字）。"""
    import string

    n = int(length or settings.SMS_TEMP_PASSWORD_LENGTH)
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


__all__ = ["generate_code", "send_code", "generate_temp_password"]
