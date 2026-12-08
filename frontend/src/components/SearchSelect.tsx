import { useEffect, useMemo, useRef, useState } from 'react'
import { IconSearch } from './icons'

export interface SearchSelectOption {
  value: string
  label: string
  /** 副标题，参与搜索但不与主标签重复展示 */
  hint?: string
}

interface SearchSelectProps {
  value: string
  options: SearchSelectOption[]
  onChange: (value: string) => void
  placeholder?: string
  emptyText?: string
  disabled?: boolean
  /** 右侧说明文字（不参与搜索） */
  helper?: string
}

/**
 * 可搜索下拉。
 *
 * 原生 <select> 在人才几百上千人时等于不可用——既不能输入也不能模糊匹配，
 * 只能一条条翻。这里用「输入框 + 过滤列表」替代：输入即时过滤，
 * 匹配主标签与副标题（部门/职级），回车选第一个，Esc 关闭，点外部收起。
 */
export function SearchSelect({
  value,
  options,
  onChange,
  placeholder = '输入关键词搜索',
  emptyText = '没有匹配的选项',
  disabled = false,
  helper,
}: SearchSelectProps) {
  const [open, setOpen] = useState(false)
  const [keyword, setKeyword] = useState('')
  const wrapRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const current = options.find((o) => o.value === value)

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    if (!kw) return options
    return options.filter((o) => `${o.label} ${o.hint ?? ''}`.toLowerCase().includes(kw))
  }, [options, keyword])

  // 点组件外部收起
  useEffect(() => {
    if (!open) return undefined
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [open])

  const pick = (v: string) => {
    onChange(v)
    setKeyword('')
    setOpen(false)
    inputRef.current?.blur()
  }

  return (
    <div className="ssearch" ref={wrapRef}>
      <div className="ssearch__box">
        <span className="ssearch__icon">
          <IconSearch />
        </span>
        <input
          ref={inputRef}
          className="ssearch__input"
          disabled={disabled}
          value={open ? keyword : current?.label ?? ''}
          placeholder={placeholder}
          onFocus={() => {
            setOpen(true)
            setKeyword('')
          }}
          onChange={(e) => {
            setKeyword(e.target.value)
            setOpen(true)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setOpen(false)
              setKeyword('')
              return
            }
            if (e.key === 'Enter' && open && filtered.length > 0) {
              e.preventDefault()
              pick(filtered[0].value)
              return
            }
            if (e.key === 'Backspace' && !keyword && value) {
              onChange('')
            }
          }}
        />
        {value ? (
          <button
            className="ssearch__clear"
            type="button"
            title="清空"
            aria-label="清空"
            onClick={() => {
              onChange('')
              setKeyword('')
            }}
          >
            ×
          </button>
        ) : null}
      </div>
      {helper ? <span className="field__hint">{helper}</span> : null}
      {open ? (
        <div className="ssearch__panel" role="listbox">
          {filtered.length === 0 ? (
            <div className="ssearch__empty">{emptyText}</div>
          ) : (
            filtered.map((o) => (
              <button
                key={o.value}
                type="button"
                role="option"
                aria-selected={o.value === value}
                className={`ssearch__item${o.value === value ? ' is-active' : ''}`}
                onClick={() => pick(o.value)}
              >
                <span className="ssearch__item-label">{o.label}</span>
                {o.hint ? <span className="ssearch__item-hint">{o.hint}</span> : null}
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  )
}
