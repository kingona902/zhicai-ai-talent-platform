# -*- coding: utf-8 -*-
"""认证契约 ``/auth/*``。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.user import CurrentUser

# 中国大陆手机号正则
_PHONE_RE = r"^1[3-9]\d{9}$"


class LoginReq(BaseModel):
    """登录入参。"""

    username: str = Field(min_length=1, max_length=64, description="用户名或手机号")
    password: str = Field(min_length=1, max_length=128, description="密码")


class Token(BaseModel):
    """令牌应答（契约：access_token/token_type/expires_in/user）。"""

    model_config = ConfigDict(from_attributes=True)

    access_token: str = Field(description="JWT 访问令牌")
    token_type: str = Field(default="bearer", description="令牌类型")
    expires_in: int = Field(default=43200, description="有效期（秒）")
    user: Optional[CurrentUser] = Field(default=None, description="登录用户信息")


class ChangePasswordReq(BaseModel):
    """修改密码入参。"""

    old_password: str = Field(min_length=1, description="原密码")
    new_password: str = Field(min_length=6, max_length=128, description="新密码")


# ------------------------------ 短信验证码 ------------------------------
class SendSmsCodeReq(BaseModel):
    """发送短信验证码入参。"""

    phone: str = Field(min_length=11, max_length=11, description="手机号")
    scene: str = Field(default="register", description="场景：register/reset_password")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: str) -> str:
        import re

        if not re.match(_PHONE_RE, v):
            raise ValueError("手机号格式不正确")
        return v


class RegisterReq(BaseModel):
    """注册（设置密码）入参。"""

    phone: str = Field(min_length=11, max_length=11, description="手机号")
    code: str = Field(min_length=4, max_length=8, description="短信验证码")
    password: str = Field(min_length=8, max_length=128, description="登录密码（至少 8 位，含大小写字母和数字）")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: str) -> str:
        import re

        if not re.match(_PHONE_RE, v):
            raise ValueError("手机号格式不正确")
        return v

    @field_validator("password")
    @classmethod
    def _check_password(cls, v: str) -> str:
        if not any(c.islower() for c in v):
            raise ValueError("密码必须包含小写字母")
        if not any(c.isupper() for c in v):
            raise ValueError("密码必须包含大写字母")
        if not any(c.isdigit() for c in v):
            raise ValueError("密码必须包含数字")
        return v


class ResetPasswordReq(BaseModel):
    """管理员重置密码入参（指定目标用户）。"""

    user_id: int = Field(description="目标用户 ID")


class ForgotPasswordReq(BaseModel):
    """自助找回密码入参（手机号验证码 + 新密码）。"""

    phone: str = Field(min_length=11, max_length=11, description="手机号")
    code: str = Field(min_length=4, max_length=8, description="短信验证码")
    new_password: str = Field(min_length=8, max_length=128, description="新密码（至少 8 位，含大小写字母和数字）")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: str) -> str:
        import re

        if not re.match(_PHONE_RE, v):
            raise ValueError("手机号格式不正确")
        return v

    @field_validator("new_password")
    @classmethod
    def _check_password(cls, v: str) -> str:
        if not any(c.islower() for c in v):
            raise ValueError("密码必须包含小写字母")
        if not any(c.isupper() for c in v):
            raise ValueError("密码必须包含大写字母")
        if not any(c.isdigit() for c in v):
            raise ValueError("密码必须包含数字")
        return v


class AdminCreateUserReq(BaseModel):
    """管理员预创建用户（无密码，员工凭手机号激活）。"""

    phone: str = Field(min_length=11, max_length=11, description="手机号")
    real_name: str = Field(min_length=1, max_length=64, description="真实姓名")
    role: str = Field(default="employee", description="角色编码")
    employee_no: Optional[str] = Field(default=None, description="工号")
    email: Optional[str] = Field(default=None, description="邮箱")
    dept_id: Optional[int] = Field(default=None, description="部门 ID")
    position_id: Optional[int] = Field(default=None, description="岗位 ID")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: str) -> str:
        import re

        if not re.match(_PHONE_RE, v):
            raise ValueError("手机号格式不正确")
        return v


#: 契约别名
LoginResult = Token

__all__ = [
    "LoginReq",
    "Token",
    "LoginResult",
    "ChangePasswordReq",
    "SendSmsCodeReq",
    "RegisterReq",
    "ResetPasswordReq",
    "AdminCreateUserReq",
    "CurrentUser",
]

