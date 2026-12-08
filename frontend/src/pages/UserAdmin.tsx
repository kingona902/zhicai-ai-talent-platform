import { useCallback, useEffect, useState } from 'react'
import { Empty, Loading, PageHeader, Panel, Pill, statusTone } from '../components/ui'
import { usersApi, authApi } from '../api/modules'
import { orgApi } from '../api/service'
import { ApiError } from '../api/client'
import type { Department } from '../types'

interface RoleLite {
  id: number
  code: string
  name: string
}

interface UserLite {
  id: number
  username: string
  real_name: string
  phone?: string
  email?: string
  role?: string
  role_name?: string
  status: string
  created_at?: string
}

const STATUS_ZH: Record<string, string> = {
  active: '正常',
  disabled: '停用',
  locked: '锁定',
  pending: '待激活',
}

export default function UserAdmin() {
  const [users, setUsers] = useState<UserLite[]>([])
  const [roles, setRoles] = useState<RoleLite[]>([])
  const [depts, setDepts] = useState<Department[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [errMsg, setErrMsg] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [resettingId, setResettingId] = useState<number | null>(null)
  const [tempPwd, setTempPwd] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)
  // 自定义确认弹窗
  const [confirm, setConfirm] = useState<{
    title: string
    message: string
    confirmText?: string
    cancelText?: string
    tone?: 'danger' | 'default'
    onConfirm: () => void
  } | null>(null)

  // 创建表单
  const [form, setForm] = useState({
    phone: '',
    real_name: '',
    role: 'employee',
    email: '',
    dept_id: '' as string | number,
  })
  const [formError, setFormError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const loadUsers = useCallback(async () => {
    setState('loading')
    setErrMsg('')
    try {
      const res = (await usersApi.list({ page_size: 200 })) as { items: UserLite[]; total: number }
      setUsers(res.items ?? [])
      setState('ready')
    } catch (e) {
      setErrMsg(e instanceof ApiError ? e.message : '用户列表加载失败')
      setState('error')
    }
  }, [])

  const loadRoles = useCallback(async () => {
    try {
      const list = (await usersApi.roles()) as RoleLite[]
      setRoles(Array.isArray(list) ? list : [])
    } catch {
      // 角色列表加载失败不阻断页面
      setRoles([{ id: 0, code: 'employee', name: '普通员工' }])
    }
  }, [])

  const loadDepts = useCallback(async () => {
    try {
      const list = await orgApi.departments()
      setDepts(Array.isArray(list) ? list : [])
    } catch {
      setDepts([])
    }
  }, [])

  useEffect(() => {
    void loadUsers()
    void loadRoles()
    void loadDepts()
  }, [loadUsers, loadRoles, loadDepts])

  const [createNotice, setCreateNotice] = useState<{ name: string; phone: string } | null>(null)
  const [opError, setOpError] = useState<string>('')

  // 编辑用户
  const [editingUser, setEditingUser] = useState<UserLite | null>(null)
  const [editForm, setEditForm] = useState<Record<string, unknown>>({})
  const [editError, setEditError] = useState('')
  const [editSubmitting, setEditSubmitting] = useState(false)

  const openEdit = (u: UserLite) => {
    setEditingUser(u)
    setEditForm({
      real_name: u.real_name || '',
      email: u.email || '',
      role: u.role || 'employee',
      dept_id: '',
      manage_dept_ids: [] as number[],
    })
    setEditError('')
  }

  const submitEdit = async () => {
    if (!editingUser) return
    if (!String(editForm.real_name || '').trim()) {
      setEditError('请输入真实姓名')
      return
    }
    setEditSubmitting(true)
    setEditError('')
    try {
      const payload: Record<string, unknown> = {
        real_name: String(editForm.real_name).trim(),
        email: editForm.email || undefined,
        role: editForm.role,
      }
      if (editForm.dept_id) payload.dept_id = Number(editForm.dept_id)
      // manager 角色才传管辖部门
      if (editForm.role === 'manager') {
        payload.manage_dept_ids = (editForm.manage_dept_ids as number[]) || []
      }
      await usersApi.update(editingUser.id, payload)
      setEditingUser(null)
      void loadUsers()
    } catch (e) {
      setEditError(e instanceof ApiError ? e.message : '保存失败')
    } finally {
      setEditSubmitting(false)
    }
  }

  const openCreate = () => {
    setForm({ phone: '', real_name: '', role: 'employee', email: '', dept_id: '' })
    setFormError('')
    setShowCreate(true)
  }

  const submitCreate = async () => {
    if (!/^1[3-9]\d{9}$/.test(form.phone)) {
      setFormError('请输入正确的手机号')
      return
    }
    if (!form.real_name.trim()) {
      setFormError('请输入真实姓名')
      return
    }
    setSubmitting(true)
    setFormError('')
    try {
      await usersApi.create({
        phone: form.phone,
        real_name: form.real_name.trim(),
        role: form.role,
        email: form.email || undefined,
        dept_id: form.dept_id ? Number(form.dept_id) : undefined,
      })
      setShowCreate(false)
      void loadUsers()
      setCreateNotice({ name: form.real_name.trim(), phone: form.phone })
    } catch (e) {
      setFormError(e instanceof ApiError ? e.message : '创建失败')
    } finally {
      setSubmitting(false)
    }
  }

  const resetPassword = (u: UserLite) => {
    setConfirm({
      title: '重置密码',
      message: `确定要重置「${u.real_name || u.username}」的密码吗？系统将生成随机临时密码，用户下次登录时需强制修改。`,
      confirmText: '重置',
      tone: 'default',
      onConfirm: async () => {
        setConfirm(null)
        setResettingId(u.id)
        try {
          const res = await authApi.resetPassword(u.id)
          setTempPwd(res.temp_password)
        } catch (e) {
          setOpError(e instanceof ApiError ? e.message : '重置失败')
        } finally {
          setResettingId(null)
        }
      },
    })
  }

  const toggleStatus = (u: UserLite) => {
    const action = u.status === 'disabled' ? '启用' : '禁用'
    setConfirm({
      title: `${action}账号`,
      message: `确定要${action}「${u.real_name || u.username}」吗？`,
      confirmText: action,
      tone: u.status === 'disabled' ? 'default' : 'danger',
      onConfirm: async () => {
        setConfirm(null)
        setBusyId(u.id)
        try {
          if (u.status === 'disabled') {
            await usersApi.enable(u.id)
          } else {
            await usersApi.disable(u.id)
          }
          void loadUsers()
        } catch (e) {
          setOpError(e instanceof ApiError ? e.message : `${action}失败`)
        } finally {
          setBusyId(null)
        }
      },
    })
  }

  const unlockUser = (u: UserLite) => {
    setConfirm({
      title: '解锁账号',
      message: `确定要解锁「${u.real_name || u.username}」吗？解锁后该用户可正常登录。`,
      confirmText: '解锁',
      tone: 'default',
      onConfirm: async () => {
        setConfirm(null)
        setBusyId(u.id)
        try {
          await usersApi.unlock(u.id)
          void loadUsers()
        } catch (e) {
          setOpError(e instanceof ApiError ? e.message : '解锁失败')
        } finally {
          setBusyId(null)
        }
      },
    })
  }

  return (
    <>
      <PageHeader
        title="用户管理"
        sub="管理员预创建账号、重置密码。员工通过手机号验证码注册激活。"
        actions={
          <button className="btn btn--primary" onClick={openCreate}>
            + 创建用户
          </button>
        }
      />

      {state === 'loading' ? (
        <Panel title="用户列表">
          <Loading rows={5} />
        </Panel>
      ) : null}
      {state === 'error' ? (
        <Panel title="用户列表">
          <div className="empty" style={{ display: 'flex', flexDirection: 'column', gap: 10, alignItems: 'center' }}>
            <span>{errMsg}</span>
            <button className="btn btn--sm" onClick={() => void loadUsers()}>
              重试
            </button>
          </div>
        </Panel>
      ) : null}
      {state === 'ready' ? (
        <Panel title="用户列表" desc={`共 ${users.length} 个账号`} flush>
          <div style={{ padding: '8px 16px 16px' }}>
            {users.length === 0 ? <Empty>暂无用户</Empty> : (
              <table className="table">
                <thead>
                  <tr>
                    <th>用户名</th>
                    <th>姓名</th>
                    <th>手机号</th>
                    <th>角色</th>
                    <th>状态</th>
                    <th>创建时间</th>
                    <th style={{ textAlign: 'right' }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td>
                        <div className="table__primary mono">{u.username}</div>
                      </td>
                      <td>{u.real_name}</td>
                      <td className="mono small">{u.phone || '–'}</td>
                      <td>{u.role_name || u.role || '–'}</td>
                      <td>
                        <Pill tone={statusTone(u.status)}>{STATUS_ZH[u.status] || u.status}</Pill>
                      </td>
                      <td className="small muted">{u.created_at ? u.created_at.slice(0, 10) : '–'}</td>
                      <td style={{ textAlign: 'right' }}>
                        <div className="row" style={{ justifyContent: 'flex-end', gap: 8 }}>
                          <button
                            className="link-btn"
                            onClick={() => openEdit(u)}
                          >
                            编辑
                          </button>
                          {u.status === 'locked' ? (
                            <button
                              className="link-btn"
                              onClick={() => unlockUser(u)}
                              disabled={busyId === u.id}
                            >
                              {busyId === u.id ? '处理中…' : '解锁'}
                            </button>
                          ) : null}
                          <button
                            className="link-btn"
                            onClick={() => resetPassword(u)}
                            disabled={resettingId === u.id}
                          >
                            {resettingId === u.id ? '重置中…' : '重置密码'}
                          </button>
                          {u.status === 'disabled' ? (
                            <button
                              className="link-btn"
                              onClick={() => toggleStatus(u)}
                              disabled={busyId === u.id}
                              style={{ color: 'var(--positive)' }}
                            >
                              启用
                            </button>
                          ) : (
                            <button
                              className="link-btn"
                              onClick={() => toggleStatus(u)}
                              disabled={busyId === u.id}
                              style={{ color: 'var(--negative)' }}
                            >
                              禁用
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Panel>
      ) : null}

      {/* 创建用户弹窗 */}
      {showCreate ? (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => !submitting && setShowCreate(false)}
        >
          <div
            className="panel"
            style={{ width: 440, padding: 24 }}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 16 }}>创建用户（预创建，待激活）</h3>
            <div className="stack" style={{ gap: 14 }}>
              <label className="field">
                <span className="field__label">手机号</span>
                <input
                  className="input"
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value.replace(/\D/g, '').slice(0, 11) })}
                  placeholder="员工将用此手机号注册激活"
                  maxLength={11}
                />
              </label>
              <label className="field">
                <span className="field__label">真实姓名</span>
                <input
                  className="input"
                  value={form.real_name}
                  onChange={(e) => setForm({ ...form, real_name: e.target.value })}
                  placeholder="请输入姓名"
                />
              </label>
              <label className="field">
                <span className="field__label">角色</span>
                <select
                  className="input"
                  value={form.role}
                  onChange={(e) => setForm({ ...form, role: e.target.value })}
                >
                  {roles.map((r) => (
                    <option key={r.id || r.code} value={r.code}>
                      {r.name}（{r.code}）
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field__label">归属部门</span>
                <select
                  className="input"
                  value={String(form.dept_id || '')}
                  onChange={(e) => setForm({ ...form, dept_id: e.target.value })}
                >
                  <option value="">请选择部门</option>
                  {depts.map((d) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field__label">邮箱（选填）</span>
                <input
                  className="input"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                  placeholder="可选"
                />
              </label>
              {formError ? (
                <div className="login__error" role="alert" style={{ margin: 0 }}>
                  {formError}
                </div>
              ) : null}
              <div className="row" style={{ justifyContent: 'flex-end', gap: 8 }}>
                <button className="btn" onClick={() => setShowCreate(false)} disabled={submitting}>
                  取消
                </button>
                <button className="btn btn--primary" onClick={() => void submitCreate()} disabled={submitting}>
                  {submitting ? '创建中…' : '创建'}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* 编辑用户弹窗 */}
      {editingUser ? (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => !editSubmitting && setEditingUser(null)}
        >
          <div
            className="panel"
            style={{ width: 480, padding: 24, maxHeight: '90vh', overflow: 'auto' }}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 16 }}>
              编辑用户：{editingUser.real_name || editingUser.username}
            </h3>
            <div className="stack" style={{ gap: 14 }}>
              <label className="field">
                <span className="field__label">真实姓名</span>
                <input
                  className="input"
                  value={String(editForm.real_name || '')}
                  onChange={(e) => setEditForm({ ...editForm, real_name: e.target.value })}
                />
              </label>
              <label className="field">
                <span className="field__label">邮箱</span>
                <input
                  className="input"
                  value={String(editForm.email || '')}
                  onChange={(e) => setEditForm({ ...editForm, email: e.target.value })}
                />
              </label>
              <label className="field">
                <span className="field__label">角色</span>
                <select
                  className="input"
                  value={String(editForm.role || 'employee')}
                  onChange={(e) => setEditForm({ ...editForm, role: e.target.value })}
                >
                  {roles.map((r) => (
                    <option key={r.id || r.code} value={r.code}>
                      {r.name}（{r.code}）
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field__label">归属部门</span>
                <select
                  className="input"
                  value={String(editForm.dept_id || '')}
                  onChange={(e) => setEditForm({ ...editForm, dept_id: e.target.value })}
                >
                  <option value="">不修改</option>
                  {depts.map((d) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </select>
              </label>
              {editForm.role === 'manager' ? (
                <div className="field">
                  <span className="field__label">管辖部门（可多选，决定该管理者能查看哪些部门的数据）</span>
                  <div className="stack" style={{ gap: 6, marginTop: 6 }}>
                    {depts.filter((d) => d.dept_type !== 'company').map((d) => {
                      const checked = (editForm.manage_dept_ids as number[] || []).includes(d.id)
                      return (
                        <label key={d.id} className="row" style={{ gap: 8, cursor: 'pointer' }}>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              const cur = (editForm.manage_dept_ids as number[]) || []
                              const next = e.target.checked
                                ? [...cur, d.id]
                                : cur.filter((x) => x !== d.id)
                              setEditForm({ ...editForm, manage_dept_ids: next })
                            }}
                          />
                          <span>{d.name}</span>
                          {d.leader_name ? <span className="small muted">（当前负责人：{d.leader_name}）</span> : null}
                        </label>
                      )
                    })}
                  </div>
                </div>
              ) : null}
              {editError ? (
                <div className="login__error" role="alert" style={{ margin: 0 }}>{editError}</div>
              ) : null}
              <div className="row" style={{ justifyContent: 'flex-end', gap: 8 }}>
                <button className="btn" onClick={() => setEditingUser(null)} disabled={editSubmitting}>
                  取消
                </button>
                <button className="btn btn--primary" onClick={() => void submitEdit()} disabled={editSubmitting}>
                  {editSubmitting ? '保存中…' : '保存'}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* 临时密码展示 */}
      {tempPwd ? (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => setTempPwd('')}
        >
          <div className="panel" style={{ width: 400, padding: 24 }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 12 }}>密码已重置</h3>
            <p className="small muted" style={{ marginBottom: 12 }}>
              请将以下临时密码安全地告知用户，用户登录后将被强制修改密码：
            </p>
            <div
              className="mono"
              style={{
                padding: '12px 16px',
                background: 'var(--active)',
                borderRadius: 6,
                fontSize: 18,
                letterSpacing: 2,
                textAlign: 'center',
                marginBottom: 16,
              }}
            >
              {tempPwd}
            </div>
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <button className="btn btn--primary" onClick={() => setTempPwd('')}>
                我已记录
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* 建号成功提示 */}
      {createNotice ? (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => setCreateNotice(null)}
        >
          <div className="panel" style={{ width: 400, padding: 24 }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 12 }}>账号已创建</h3>
            <p className="small muted" style={{ marginBottom: 16, lineHeight: 1.7 }}>
              请告知员工「<strong style={{ color: 'var(--text)' }}>{createNotice.name}</strong>」：
              前往登录页点击「注册激活」，使用手机号{' '}
              <span className="mono" style={{ color: 'var(--text)' }}>{createNotice.phone}</span>{' '}
              接收验证码并设置密码后即可登录。
            </p>
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <button className="btn btn--primary" onClick={() => setCreateNotice(null)}>
                知道了
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* 通用确认弹窗 */}
      {confirm ? (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => setConfirm(null)}
        >
          <div className="panel" style={{ width: 380, padding: 24 }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 10 }}>{confirm.title}</h3>
            <p className="small muted" style={{ marginBottom: 20, lineHeight: 1.7 }}>
              {confirm.message}
            </p>
            <div className="row" style={{ justifyContent: 'flex-end', gap: 8 }}>
              <button className="btn" onClick={() => setConfirm(null)}>
                {confirm.cancelText || '取消'}
              </button>
              <button
                className={confirm.tone === 'danger' ? 'btn' : 'btn btn--primary'}
                style={confirm.tone === 'danger' ? { background: 'var(--negative)', color: '#fff', borderColor: 'var(--negative)' } : undefined}
                onClick={() => confirm.onConfirm()}
              >
                {confirm.confirmText || '确定'}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* 操作错误提示 */}
      {opError ? (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => setOpError('')}
        >
          <div className="panel" style={{ width: 360, padding: 24 }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 10, color: 'var(--negative)' }}>操作失败</h3>
            <p className="small" style={{ marginBottom: 20 }}>{opError}</p>
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <button className="btn" onClick={() => setOpError('')}>
                确定
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </>
  )
}
