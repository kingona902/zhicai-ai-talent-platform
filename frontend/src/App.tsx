import { Suspense, lazy, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import Shell from './components/Shell'
import ErrorBoundary from './components/ErrorBoundary'
import { authApi } from './api/modules'
import { registerUnauthorized, getToken } from './api/client'
import { useAuth } from './store/auth'
import { Loading } from './components/ui'

/** 出错提示里用的人话页面名（只列主路由，动态参数页走兜底文案） */
const SCOPE_ZH: Record<string, string> = {
  '/': '工作台',
  '/talents': '人才档案',
  '/talents/import': '批量导入',
  '/assessments': 'AI 测评',
  '/matches': '岗位匹配',
  '/training': '智能培训',
  '/my-exams': '我的考试',
  '/my-learning': '我的学习',
  '/knowledge': '知识库问答',
  '/analytics': '数据决策',
  '/skills': 'AI 中台',
  '/platform': '平台管理',
  '/ops': '运维监控',
}

const Login = lazy(() => import('./pages/Login'))
const Register = lazy(() => import('./pages/Register'))
const ForgotPassword = lazy(() => import('./pages/ForgotPassword'))
const ChangePassword = lazy(() => import('./pages/ChangePassword'))
const Dashboard = lazy(() => import('./pages/Dashboard'))
const TalentList = lazy(() => import('./pages/TalentList'))
const TalentDetail = lazy(() => import('./pages/TalentDetail'))
const TalentImport = lazy(() => import('./pages/TalentImport'))
const Assessments = lazy(() => import('./pages/Assessments'))
const AssessmentRun = lazy(() => import('./pages/AssessmentRun'))
const Matches = lazy(() => import('./pages/Matches'))
const MatchResult = lazy(() => import('./pages/MatchResult'))
const Training = lazy(() => import('./pages/Training'))
const TrainingPlan = lazy(() => import('./pages/TrainingPlan'))
const MyExams = lazy(() => import('./pages/MyExams'))
const MyLearning = lazy(() => import('./pages/MyLearning'))
const Knowledge = lazy(() => import('./pages/Knowledge'))
const Analytics = lazy(() => import('./pages/Analytics'))
const Skills = lazy(() => import('./pages/Skills'))
const Platform = lazy(() => import('./pages/Platform'))
const UserAdmin = lazy(() => import('./pages/UserAdmin'))
const OrgStructure = lazy(() => import('./pages/OrgStructure'))
const Ops = lazy(() => import('./pages/Ops'))
const NotFound = lazy(() => import('./pages/NotFound'))

function PageFallback() {
  return (
    <div style={{ padding: 24 }}>
      <Loading rows={4} />
    </div>
  )
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { user, token, loading } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()

  useEffect(() => {
    registerUnauthorized(() => nav('/login', { replace: true }))
  }, [nav])

  // 本机没有 token 时不必等待：直接跳登录页。
  const pending = loading && Boolean(token)
  if (pending) {
    return (
      <div style={{ padding: 48 }}>
        <Loading rows={5} />
      </div>
    )
  }
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />
  // 强制改密：管理员重置后用户登录必须先改密码
  if (user.must_change_password && loc.pathname !== '/change-password') {
    return <Navigate to="/change-password" replace />
  }
  return <>{children}</>
}

function Bootstrap({ children }: { children: React.ReactNode }) {
  const { user, token, setUser, clear } = useAuth()
  const [checked, setChecked] = useState(false)

  useEffect(() => {
    let alive = true
    const run = async () => {
      if (!token || user) {
        if (alive) setChecked(true)
        return
      }
      try {
        const me = await authApi.me()
        if (alive) setUser(me)
      } catch {
        if (alive) clear()
      } finally {
        if (alive) setChecked(true)
      }
    }
    void run()
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

  // 无 token 时无需等待：本机一定没有登录态，直接放行，
  // 避免首屏停在骨架屏（也是 SSR / effect 未触发时的兜底）。
  if (!token && !checked) return <>{children}</>
  if (!checked) {
    return (
      <div style={{ padding: 48 }}>
        <Loading rows={5} />
      </div>
    )
  }
  return <>{children}</>
}

export default function App() {
  const loc = useLocation()
  const isLogin = loc.pathname === '/login' || loc.pathname === '/register' || loc.pathname === '/forgot-password'

  return (
    <ErrorBoundary>
      <Suspense fallback={<PageFallback />}>
        <Bootstrap>
          {isLogin ? (
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route path="/register" element={<Register />} />
              <Route path="/forgot-password" element={<ForgotPassword />} />
              <Route path="*" element={<Navigate to="/login" replace />} />
            </Routes>
          ) : (
            <RequireAuth>
              <Shell>
                {/* key 跟着路由走：换页面自动清掉上一页的错误状态，
                    坏掉的页面不会把整站卡在报错界面 */}
                <ErrorBoundary key={loc.pathname} scope={SCOPE_ZH[loc.pathname] || '当前页面'}>
                  <Routes>
                    <Route path="/" element={<Dashboard />} />
                    <Route path="/talents/pool" element={<TalentList />} />
                    <Route path="/talents" element={<TalentList />} />
                    <Route path="/talents/import" element={<TalentImport />} />
                    <Route path="/talents/:id" element={<TalentDetail />} />
                    <Route path="/assessments" element={<Assessments />} />
                    <Route path="/assessments/:taskId" element={<AssessmentRun />} />
                    <Route path="/matches" element={<Matches />} />
                    <Route path="/matches/:taskId" element={<MatchResult />} />
                    <Route path="/training" element={<Training />} />
                    <Route path="/training/plans/:id" element={<TrainingPlan />} />
                    <Route path="/my-exams" element={<MyExams />} />
                    <Route path="/my-learning" element={<MyLearning />} />
                    <Route path="/knowledge" element={<Knowledge />} />
                    <Route path="/analytics" element={<Analytics />} />
                    <Route path="/skills" element={<Skills />} />
                    <Route path="/platform" element={<Platform />} />
                    <Route path="/ops" element={<Ops />} />
                    <Route path="/users" element={<UserAdmin />} />
                    <Route path="/org" element={<OrgStructure />} />
                    <Route path="/change-password" element={<ChangePassword />} />
                    <Route path="*" element={<NotFound />} />
                  </Routes>
                </ErrorBoundary>
              </Shell>
            </RequireAuth>
          )}
        </Bootstrap>
      </Suspense>
    </ErrorBoundary>
  )
}
