import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { authApi } from '../api/modules'
import { ApiError } from '../api/client'
import './Login.css'

const PHONE_RE = /^1[3-9]\d{9}$/

function isStrongPwd(p: string): boolean {
  return p.length >= 8 && /[a-z]/.test(p) && /[A-Z]/.test(p) && /\d/.test(p)
}

export default function ForgotPassword() {
  const nav = useNavigate()
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [countdown, setCountdown] = useState(0)
  const [devCode, setDevCode] = useState('')

  useEffect(() => {
    if (countdown <= 0) return
    const t = setTimeout(() => setCountdown((c) => c - 1), 1000)
    return () => clearTimeout(t)
  }, [countdown])

  const sendCode = async () => {
    if (!PHONE_RE.test(phone)) {
      setError('请输入正确的手机号')
      return
    }
    setSending(true)
    setError('')
    try {
      const res = await authApi.sendSmsCode(phone, 'reset_password')
      if (res.code) setDevCode(res.code)
      setCountdown(60)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '验证码发送失败')
    } finally {
      setSending(false)
    }
  }

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (submitting) return
    if (!PHONE_RE.test(phone)) {
      setError('请输入正确的手机号')
      return
    }
    if (!code.trim()) {
      setError('请输入验证码')
      return
    }
    if (!isStrongPwd(newPassword)) {
      setError('新密码至少 8 位，需包含大小写字母和数字')
      return
    }
    if (newPassword !== confirm) {
      setError('两次输入的密码不一致')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      await authApi.forgotPassword(phone, code.trim(), newPassword)
      alert('密码已重置，请使用新密码登录。')
      nav('/login', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '密码重置失败，请稍后重试。')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="login">
      <section className="login__panel" style={{ margin: '0 auto', maxWidth: 480 }}>
        <div className="login__card">
          <h2 className="login__title">找回密码</h2>
          <p className="login__sub">通过手机号验证码重置登录密码。</p>

          <form className="login__form" onSubmit={submit} noValidate>
            <label className="field">
              <span className="field__label">手机号</span>
              <input
                className="input"
                value={phone}
                onChange={(e) => setPhone(e.target.value.replace(/\D/g, '').slice(0, 11))}
                autoComplete="tel"
                placeholder="请输入手机号"
                inputMode="numeric"
                maxLength={11}
              />
            </label>

            <label className="field">
              <span className="field__label">验证码</span>
              <div className="row" style={{ gap: 8 }}>
                <input
                  className="input"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 8))}
                  autoComplete="one-time-code"
                  placeholder="请输入验证码"
                  inputMode="numeric"
                />
                <button
                  type="button"
                  className="btn"
                  style={{ minWidth: 132, whiteSpace: 'nowrap' }}
                  onClick={() => void sendCode()}
                  disabled={sending || countdown > 0}
                >
                  {sending ? '发送中…' : countdown > 0 ? `${countdown}s 后重发` : '获取验证码'}
                </button>
              </div>
              {devCode ? (
                <div className="small" style={{ marginTop: 4, color: 'var(--positive)' }}>
                  开发环境验证码：<span className="mono">{devCode}</span>
                </div>
              ) : null}
            </label>

            <label className="field">
              <span className="field__label">新密码</span>
              <input
                className="input"
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                autoComplete="new-password"
              />
              <span className="field__hint">至少 8 位，需包含大小写字母和数字</span>
            </label>

            <label className="field">
              <span className="field__label">确认新密码</span>
              <input
                className="input"
                type="password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                autoComplete="new-password"
                placeholder="再次输入新密码"
              />
            </label>

            {error ? (
              <div className="login__error" role="alert">
                {error}
              </div>
            ) : null}

            <button className="btn btn--primary login__submit" type="submit" disabled={submitting}>
              {submitting ? '提交中…' : '重置密码'}
            </button>
          </form>

          <div className="login__legal">
            想起密码了？<Link to="/login">返回登录</Link>
          </div>
        </div>
      </section>
    </div>
  )
}
