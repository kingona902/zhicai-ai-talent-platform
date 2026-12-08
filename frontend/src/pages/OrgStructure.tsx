import { useCallback, useEffect, useMemo, useState } from 'react'
import { Empty, Loading, PageHeader, Panel, Pill } from '../components/ui'
import { usersApi } from '../api/modules'
import { orgApi } from '../api/service'
import { ApiError } from '../api/client'
import type { Department } from '../types'

interface UserLite {
  id: number
  username: string
  real_name: string
}

const DEPT_TYPE_ZH: Record<string, string> = {
  company: '集团',
  center: '中心',
  department: '部门',
  team: '团队',
}

/** 递归把树拍平，方便按 id 查找 */
function flattenTree(nodes: Department[]): Department[] {
  const out: Department[] = []
  const walk = (list: Department[]) => {
    for (const n of list) {
      out.push(n)
      if (n.children && n.children.length) walk(n.children)
    }
  }
  walk(nodes)
  return out
}

export default function OrgStructure() {
  const [tree, setTree] = useState<Department[]>([])
  const [flat, setFlat] = useState<Department[]>([])
  const [users, setUsers] = useState<UserLite[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [errMsg, setErrMsg] = useState('')
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [editing, setEditing] = useState<Department | null>(null)
  const [creating, setCreating] = useState(false)
  const [parentForNew, setParentForNew] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState('')

  // 编辑/新建表单
  const [form, setForm] = useState<Record<string, unknown>>({})

  const load = useCallback(async () => {
    setState('loading')
    setErrMsg('')
    try {
      const [t, u] = await Promise.all([
        orgApi.departmentsTree(true),
        usersApi.list({ page_size: 200 }).then((r) => (r as { items: UserLite[] }).items ?? []),
      ])
      const list = Array.isArray(t) ? t : []
      setTree(list)
      setFlat(flattenTree(list))
      setUsers(Array.isArray(u) ? u : [])
      setState('ready')
    } catch (e) {
      setErrMsg(e instanceof ApiError ? e.message : '组织架构加载失败')
      setState('error')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const selected = useMemo(
    () => flat.find((d) => d.id === selectedId) ?? null,
    [flat, selectedId],
  )

  const openCreate = (parentId: number | null) => {
    setParentForNew(parentId)
    setForm({
      code: '',
      name: '',
      short_name: '',
      parent_id: parentId,
      dept_type: parentId ? 'department' : 'company',
      leader_id: null,
      cost_center: '',
      location: '',
      headcount: 0,
      description: '',
    })
    setFormError('')
    setCreating(true)
    setEditing(null)
  }

  const openEdit = (dept: Department) => {
    setForm({
      code: dept.code,
      name: dept.name,
      short_name: dept.short_name || '',
      parent_id: dept.parent_id ?? null,
      dept_type: dept.dept_type || 'department',
      leader_id: dept.leader_id ?? null,
      cost_center: dept.cost_center || '',
      location: dept.location || '',
      headcount: dept.headcount || 0,
      description: dept.description || '',
      sort_order: dept.sort_order || 0,
      status: dept.status || 'enabled',
    })
    setFormError('')
    setEditing(dept)
    setCreating(false)
  }

  const closeForm = () => {
    setCreating(false)
    setEditing(null)
  }

  const submitForm = async () => {
    if (!String(form.name || '').trim()) {
      setFormError('请输入部门名称')
      return
    }
    if (!String(form.code || '').trim()) {
      setFormError('请输入部门编码')
      return
    }
    setBusy(true)
    setFormError('')
    try {
      if (creating) {
        await orgApi.createDepartment(form)
      } else if (editing) {
        await orgApi.updateDepartment(editing.id, form)
      }
      closeForm()
      await load()
    } catch (e) {
      setFormError(e instanceof ApiError ? e.message : '保存失败')
    } finally {
      setBusy(false)
    }
  }

  const removeDept = async (dept: Department) => {
    if (!window.confirm(`确定要禁用部门「${dept.name}」吗？\n该部门下不能有启用的子部门。`)) return
    setBusy(true)
    try {
      await orgApi.removeDepartment(dept.id)
      if (selectedId === dept.id) setSelectedId(null)
      await load()
    } catch (e) {
      alert(e instanceof ApiError ? e.message : '操作失败')
    } finally {
      setBusy(false)
    }
  }

  const renderNode = (node: Department, depth: number) => (
    <div key={node.id}>
      <div
        className="row"
        style={{
          padding: '8px 12px',
          cursor: 'pointer',
          background: selectedId === node.id ? 'var(--active)' : 'transparent',
          borderRadius: 6,
          gap: 8,
          alignItems: 'center',
          paddingLeft: 12 + depth * 20,
        }}
        onClick={() => setSelectedId(node.id)}
      >
        <span style={{ flex: 1, fontWeight: selectedId === node.id ? 600 : 400 }}>
          {node.name}
          <span className="small muted" style={{ marginLeft: 8 }}>
            {node.code} · {DEPT_TYPE_ZH[node.dept_type || 'department'] || node.dept_type}
          </span>
        </span>
        {node.status === 'disabled' ? <Pill tone="warning">已禁用</Pill> : null}
        {node.leader_name ? (
          <span className="small muted">负责人：{node.leader_name}</span>
        ) : null}
        <button
          className="link-btn"
          onClick={(e) => {
            e.stopPropagation()
            openCreate(node.id)
          }}
        >
          + 子部门
        </button>
        <button
          className="link-btn"
          onClick={(e) => {
            e.stopPropagation()
            openEdit(node)
          }}
        >
          编辑
        </button>
        <button
          className="link-btn"
          style={{ color: 'var(--negative)' }}
          onClick={(e) => {
            e.stopPropagation()
            void removeDept(node)
          }}
          disabled={busy}
        >
          禁用
        </button>
      </div>
      {node.children && node.children.length > 0
        ? node.children.map((c) => renderNode(c, depth + 1))
        : null}
    </div>
  )

  return (
    <>
      <PageHeader
        title="组织架构"
        sub="管理部门树形结构与负责人。设置部门负责人后，该用户自动获得部门管理者权限。"
        actions={
          <button className="btn btn--primary" onClick={() => openCreate(null)}>
            + 新增顶级部门
          </button>
        }
      />

      <div className="row" style={{ alignItems: 'flex-start', gap: 16 }}>
        {/* 左侧树 */}
        <Panel title="部门树" style={{ flex: 1, minWidth: 0 }} flush>
          {state === 'loading' ? (
            <div style={{ padding: 16 }}><Loading rows={6} /></div>
          ) : state === 'error' ? (
            <div style={{ padding: 16, color: 'var(--negative)' }}>{errMsg}</div>
          ) : tree.length === 0 ? (
            <div style={{ padding: 16 }}><Empty>暂无部门</Empty></div>
          ) : (
            <div style={{ padding: 8 }}>
              {tree.map((n) => renderNode(n, 0))}
            </div>
          )}
        </Panel>

        {/* 右侧详情 */}
        <Panel title="部门详情" style={{ width: 380, flexShrink: 0 }} flush>
          {selected ? (
            <div className="stack" style={{ padding: 16, gap: 10 }}>
              <div>
                <div className="small muted">部门名称</div>
                <div style={{ fontWeight: 600 }}>{selected.name}</div>
              </div>
              <div className="row" style={{ gap: 16 }}>
                <div>
                  <div className="small muted">编码</div>
                  <div>{selected.code}</div>
                </div>
                <div>
                  <div className="small muted">类型</div>
                  <div>{DEPT_TYPE_ZH[selected.dept_type || 'department'] || selected.dept_type}</div>
                </div>
              </div>
              <div>
                <div className="small muted">负责人</div>
                <div>{selected.leader_name || '–'}</div>
              </div>
              <div className="row" style={{ gap: 16 }}>
                <div>
                  <div className="small muted">编制</div>
                  <div>{selected.headcount ?? 0}</div>
                </div>
                <div>
                  <div className="small muted">在册</div>
                  <div>{selected.staff_count ?? 0}</div>
                </div>
              </div>
              <div>
                <div className="small muted">办公地点</div>
                <div>{selected.location || '–'}</div>
              </div>
              <div>
                <div className="small muted">成本中心</div>
                <div>{selected.cost_center || '–'}</div>
              </div>
              <div>
                <div className="small muted">职责描述</div>
                <div className="small">{selected.description || '–'}</div>
              </div>
            </div>
          ) : (
            <div style={{ padding: 16 }}><Empty>点击左侧部门查看详情</Empty></div>
          )}
        </Panel>
      </div>

      {/* 编辑/新建弹窗 */}
      {creating || editing ? (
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
          onClick={() => !busy && closeForm()}
        >
          <div
            className="panel"
            style={{ width: 520, padding: 24, maxHeight: '90vh', overflow: 'auto' }}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 style={{ fontSize: 16, fontWeight: 500, marginBottom: 16 }}>
              {creating ? '新增部门' : `编辑部门：${editing?.name || ''}`}
            </h3>
            <div className="stack" style={{ gap: 14 }}>
              <div className="row" style={{ gap: 12 }}>
                <label className="field" style={{ flex: 1 }}>
                  <span className="field__label">部门编码 *</span>
                  <input
                    className="input"
                    value={String(form.code || '')}
                    onChange={(e) => setForm({ ...form, code: e.target.value })}
                    placeholder="如 D009"
                  />
                </label>
                <label className="field" style={{ flex: 2 }}>
                  <span className="field__label">部门名称 *</span>
                  <input
                    className="input"
                    value={String(form.name || '')}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="如 数据治理部"
                  />
                </label>
              </div>
              <label className="field">
                <span className="field__label">简称</span>
                <input
                  className="input"
                  value={String(form.short_name || '')}
                  onChange={(e) => setForm({ ...form, short_name: e.target.value })}
                />
              </label>
              <div className="row" style={{ gap: 12 }}>
                <label className="field" style={{ flex: 1 }}>
                  <span className="field__label">上级部门</span>
                  <select
                    className="input"
                    value={String(form.parent_id ?? '')}
                    onChange={(e) => setForm({ ...form, parent_id: e.target.value ? Number(e.target.value) : null })}
                  >
                    <option value="">无（顶级）</option>
                    {flat
                      .filter((d) => d.id !== editing?.id)
                      .map((d) => (
                        <option key={d.id} value={d.id}>{d.name}</option>
                      ))}
                  </select>
                </label>
                <label className="field" style={{ flex: 1 }}>
                  <span className="field__label">部门类型</span>
                  <select
                    className="input"
                    value={String(form.dept_type || 'department')}
                    onChange={(e) => setForm({ ...form, dept_type: e.target.value })}
                  >
                    {Object.entries(DEPT_TYPE_ZH).map(([k, v]) => (
                      <option key={k} value={k}>{v}</option>
                    ))}
                  </select>
                </label>
              </div>
              <label className="field">
                <span className="field__label">负责人（选中后自动授予部门管理者权限）</span>
                <select
                  className="input"
                  value={String(form.leader_id ?? '')}
                  onChange={(e) => setForm({ ...form, leader_id: e.target.value ? Number(e.target.value) : null })}
                >
                  <option value="">未指定</option>
                  {users.map((u) => (
                    <option key={u.id} value={u.id}>{u.real_name}（{u.username}）</option>
                  ))}
                </select>
              </label>
              <div className="row" style={{ gap: 12 }}>
                <label className="field" style={{ flex: 1 }}>
                  <span className="field__label">办公地点</span>
                  <input
                    className="input"
                    value={String(form.location || '')}
                    onChange={(e) => setForm({ ...form, location: e.target.value })}
                  />
                </label>
                <label className="field" style={{ flex: 1 }}>
                  <span className="field__label">成本中心</span>
                  <input
                    className="input"
                    value={String(form.cost_center || '')}
                    onChange={(e) => setForm({ ...form, cost_center: e.target.value })}
                  />
                </label>
              </div>
              <label className="field">
                <span className="field__label">编制人数</span>
                <input
                  className="input"
                  type="number"
                  value={Number(form.headcount || 0)}
                  onChange={(e) => setForm({ ...form, headcount: Number(e.target.value) })}
                />
              </label>
              <label className="field">
                <span className="field__label">职责描述</span>
                <textarea
                  className="input"
                  rows={3}
                  value={String(form.description || '')}
                  onChange={(e) => setForm({ ...form, description: e.target.value })}
                />
              </label>
              {formError ? (
                <div className="login__error" role="alert" style={{ margin: 0 }}>{formError}</div>
              ) : null}
              <div className="row" style={{ justifyContent: 'flex-end', gap: 8 }}>
                <button className="btn" onClick={closeForm} disabled={busy}>取消</button>
                <button className="btn btn--primary" onClick={() => void submitForm()} disabled={busy}>
                  {busy ? '保存中…' : '保存'}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  )
}
