import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/modules'
import { ApiError } from '../api/client'
import { useAuth } from '../store/auth'

function isStrongPwd(p: string): boolean {
  return p.length >= 8 && /[a-z]/.test(p) && /[A-Z]/.test(p) && /\d/.test(p)
}

export default function ChangePassword() {
  const nav = useNavigate()
  const { user, clear } = useAuth()
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (submitting) return
    if (!oldPassword) {
      setError('请输入原密码')
      return
    }
    if (!isStrongPwd(newPassword)) {
      setError('新密码至少 8 位，需包含大小写字母和数字')
      return
    }
    if (newPassword !== confirm) {
      setError('两次输入的新密码不一致')
      return
    }
    if (newPassword === oldPassword) {
      setError('新密码不能与原密码相同')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      await authApi.changePassword(oldPassword, newPassword)
      // 改密成功后清掉登录态，强制重新登录
      clear()
      nav('/login', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '密码修改失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div style={{ maxWidth: 460, margin: '64px auto', padding: 24 }}>
      <div className="panel" style={{ padding: 28 }}>
        <h2 style={{ fontSize: 18, fontWeight: 500, marginBottom: 4 }}>修改密码</h2>
        <p className="small muted" style={{ marginBottom: 20 }}>
          {user?.must_change_password ? '管理员已重置您的密码，请设置新密码后继续使用。' : '为了账号安全，请定期修改密码。'}
        </p>
        <form className="stack" style={{ gap: 16 }} onSubmit={submit} noValidate>
          <label className="field">
            <span className="field__label">原密码</span>
            <input
              className="input"
              type="password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              autoComplete="current-password"
              placeholder="请输入原密码"
            />
          </label>
          <label className="field">
            <span className="field__label">新密码</span>
            <input
              className="input"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              placeholder="至少 8 位，含大小写字母和数字"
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
            <div className="login__error" role="alert" style={{ margin: 0 }}>
              {error}
            </div>
          ) : null}
          <button className="btn btn--primary" type="submit" disabled={submitting}>
            {submitting ? '提交中…' : '确认修改'}
          </button>
        </form>
      </div>
    </div>
  )
}
