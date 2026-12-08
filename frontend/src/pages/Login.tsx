import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { authApi } from '../api/modules'
import { ApiError } from '../api/client'
import { useAuth } from '../store/auth'
import './Login.css'

const DEMO_ACCOUNTS = [
  { username: 'admin', password: 'Admin@2026', role: '系统管理员' },
  { username: 'hr', password: 'Hr@2026', role: 'HR 专员' },
  { username: 'manager', password: 'Manager@2026', role: '部门管理者' },
  { username: 'employee', password: 'Employee@2026', role: '普通员工' },
]

// 左侧面板只放「这里能做什么」的平实清单——不写营销大词。
// 名称与侧边导航保持一致，用户登录后看到的还是这几个入口。
const MODULES = [
  { title: '人才档案', text: '在册信息、能力画像与标签' },
  { title: 'AI 测评', text: '组卷下发、阅卷与短板研判' },
  { title: '岗位匹配', text: '可解释的候选人推荐' },
  { title: '智能培训', text: '学习计划与进度跟踪' },
]

function BrandMark() {
  return (
    <svg className="login__mark-svg" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <path
        d="M6 24.5 16 5l10 19.5"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M10.4 24.5h11.2" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
      <circle cx="16" cy="17" r="2.6" fill="currentColor" />
    </svg>
  )
}

export default function Login() {
  const nav = useNavigate()
  const { user, setAuth } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [filled, setFilled] = useState('')

  useEffect(() => {
    if (user) nav('/', { replace: true })
  }, [user, nav])

  const fill = (u: string, p: string) => {
    setUsername(u)
    setPassword(p)
    setError('')
    setFilled(u)
  }

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (submitting) return
    if (!username.trim() || !password) {
      setError('请输入用户名与密码。')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const res = await authApi.login(username.trim(), password)
      setAuth(res.access_token, res.user)
      nav('/', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '登录失败，请稍后重试。')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="login">
      <section className="login__brand">
        <div className="login__mark">
          <BrandMark />
          <div>
            <div className="login__wordmark">智才</div>
            <div className="login__wordmark-sub">AI 数字化人才平台</div>
          </div>
        </div>

        <div className="login__claim">
          <h1 className="login__headline">人才管理工作台</h1>
          <p className="login__lede">档案、测评、匹配、培训与问数，日常人才工作在一个入口完成。</p>
        </div>

        <ul className="login__caps">
          {MODULES.map((m) => (
            <li key={m.title} className="login__cap">
              <div>
                <div className="login__cap-title">{m.title}</div>
                <div className="login__cap-text">{m.text}</div>
              </div>
            </li>
          ))}
        </ul>

        <div className="login__foot">内网部署 · 数据不出域 · 调用全程留痕</div>
      </section>

      <section className="login__panel">
        <div className="login__card">
          <h2 className="login__title">登录</h2>
          <p className="login__sub">使用企业账号进入平台。</p>

          <form className="login__form" onSubmit={submit} noValidate>
            <label className="field">
              <span className="field__label">用户名</span>
              <input
                className="input"
                value={username}
                onChange={(e) => {
                  setUsername(e.target.value)
                  setFilled('')
                }}
                autoComplete="username"
                placeholder="请输入用户名"
                spellCheck={false}
              />
            </label>
            <label className="field">
              <span className="field__label">密码</span>
              <input
                className="input"
                type="password"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value)
                  setFilled('')
                }}
                autoComplete="current-password"
                placeholder="请输入密码"
              />
            </label>

            {error ? (
              <div className="login__error" role="alert">
                {error}
              </div>
            ) : null}

            <button className="btn btn--primary login__submit" type="submit" disabled={submitting}>
              {submitting ? '正在登录…' : '登录'}
            </button>
          </form>

          <div className="login__demo">
            <div className="login__demo-head">
              <span>演示账号</span>
              <span className="small muted">点击填入</span>
            </div>
            <ul className="login__demo-list">
              {DEMO_ACCOUNTS.map((a) => (
                <li key={a.username}>
                  <button
                    type="button"
                    className={`login__demo-item${filled === a.username ? ' login__demo-item--filled' : ''}`}
                    onClick={() => fill(a.username, a.password)}
                  >
                    <span className="login__demo-user mono">{a.username}</span>
                    <span className="login__demo-pwd mono">{a.password}</span>
                    <span className="login__demo-role">{a.role}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <div className="login__legal">
            登录即表示同意《平台使用与数据安全规范》
          </div>

          <div className="login__aux">
            <Link to="/register" className="login__aux-link">
              注册激活
            </Link>
            <span className="login__aux-sep" />
            <Link to="/forgot-password" className="login__aux-link login__aux-link--muted">
              忘记密码
            </Link>
          </div>
        </div>
      </section>
    </div>
  )
}
