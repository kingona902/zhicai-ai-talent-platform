/**
 * 测试专用入口：把关键组件挂到 globalThis，供 e2e 脚本在 Node/jsdom 里渲染。
 * 不会被正式页面使用（index.html 仍指向 main.tsx 的打包产物）。
 */
import { MemoryRouter } from 'react-router-dom'
import * as React from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import App from './App'
import Login from './pages/Login'
import Shell from './components/Shell'
import Skills from './pages/Skills'
import MyExams from './pages/MyExams'
import MyLearning from './pages/MyLearning'
import Ops from './pages/Ops'
import { useAuth } from './store/auth'
import {
  NAV_GROUPS,
  filterNavGroups,
  orderNavGroups,
  findNavItem,
  routeGuard,
  isCollapsible,
  isGroupCollapsed,
  toggleGroupCollapsed,
  resetCollapseMemory,
} from './components/nav'
import { PageHeader, Panel, KpiStrip, Pill, Loading, Empty } from './components/ui'
import NotificationBell from './components/NotificationBell'

;(globalThis as unknown as Record<string, unknown>).__app_test__ = {
  App,
  Login,
  Shell,
  Skills,
  MyExams,
  MyLearning,
  Ops,
  MemoryRouter,
  React,
  createRoot,
  renderToStaticMarkup,
  useAuth,
  NAV_GROUPS,
  filterNavGroups,
  orderNavGroups,
  findNavItem,
  routeGuard,
  isCollapsible,
  isGroupCollapsed,
  toggleGroupCollapsed,
  resetCollapseMemory,
  PageHeader,
  Panel,
  KpiStrip,
  Pill,
  Loading,
  Empty,
  NotificationBell,
}