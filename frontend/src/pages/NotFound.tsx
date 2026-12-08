import { Link } from 'react-router-dom'
import { PageHeader } from '../components/ui'

export default function NotFound() {
  return (
    <>
      <PageHeader title="页面不存在" sub="这个地址没有对应的功能页，可能链接已经调整。" />
      <div className="empty" style={{ padding: 40 }}>
        返回 <Link to="/" style={{ textDecoration: 'underline' }}>平台总览</Link>
      </div>
    </>
  )
}
