import { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import type { ChartSpec } from '../types'

export interface ChartProps {
  spec: ChartSpec
  data: Record<string, unknown>[]
  height?: number
  /** 覆盖默认系列，例如多系列折线 */
  option?: echarts.EChartsOption
  emptyText?: string
}

const AXIS_LABEL = { color: '#5d5f60', fontSize: 11.5 }
const GRID = { color: '#f0f1f2' }

/** 统一图表样式：单系列、淡横向网格、无 y 轴线、无阴影 */
function buildOption(spec: ChartSpec, data: Record<string, unknown>[]): echarts.EChartsOption {
  const x = spec.x ?? 'name'
  const y = spec.y ?? 'value'
  const unit = spec.unit ?? ''
  const base: echarts.EChartsOption = {
    animationDuration: 420,
    grid: { left: 8, right: 16, top: 16, bottom: 4, containLabel: true },
    tooltip: {
      trigger: spec.type === 'pie' ? 'item' : 'axis',
      backgroundColor: '#fff',
      borderColor: '#e8eaec',
      borderWidth: 1,
      padding: [8, 10],
      textStyle: { color: '#131416', fontSize: 12 },
      axisPointer: { type: spec.type === 'bar' ? 'shadow' : 'line', lineStyle: { color: '#cdced1' } },
    },
  }

  if (spec.type === 'pie') {
    return {
      ...base,
      tooltip: { ...(base.tooltip as object), trigger: 'item', formatter: `{b}<br/>{c}${unit} ({d}%)` },
      legend: { bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { ...AXIS_LABEL, fontSize: 12 } },
      series: [
        {
          type: 'pie',
          radius: ['52%', '74%'],
          center: ['50%', '44%'],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: '#fff', borderWidth: 2 },
          label: { show: false },
          labelLine: { show: false },
          data: data.map((d, i) => ({
            name: String(d[x] ?? ''),
            value: Number(d[y] ?? 0),
            itemStyle: { color: ['#1b6c80', '#2f70bb', '#a86f0c', '#6b8f8a', '#8a8f9c', '#c9cdd2'][i % 6] },
          })),
        },
      ],
    }
  }

  if (spec.type === 'radar') {
    const dims = data.map((d) => String(d[x] ?? ''))
    const benchmarks = data.map((d) => Number((d.benchmark as number) ?? 60))
    return {
      ...base,
      radar: {
        indicator: dims.map((d) => ({ name: d, max: 100 })),
        radius: '66%',
        splitNumber: 4,
        axisName: { color: '#5d5f60', fontSize: 11.5 },
        splitLine: { lineStyle: { color: GRID.color } },
        splitArea: { areaStyle: { color: ['#ffffff', '#fbfcfc'] } },
      },
      tooltip: { ...(base.tooltip as object), trigger: 'item' },
      series: [
        {
          type: 'radar',
          symbolSize: 4,
          lineStyle: { width: 2, color: '#1b6c80' },
          itemStyle: { color: '#1b6c80' },
          areaStyle: { color: 'rgba(27,108,128,0.10)' },
          data: [{ value: data.map((d) => Number((d[y] as number) ?? 0)), name: '本人才' }],
        },
        {
          type: 'radar',
          symbolSize: 0,
          lineStyle: { width: 1, color: '#b5babd', type: 'dashed' },
          data: [{ value: benchmarks, name: '同岗位基准' }],
        },
      ],
    }
  }

  if (spec.type === 'heatmap') {
    const xs = Array.from(new Set(data.map((d) => String(d[x] ?? ''))))
    const ys = Array.from(new Set(data.map((d) => String(d[(spec.series as string) ?? 'series'] ?? ''))))
    return {
      ...base,
      grid: { left: 8, right: 16, top: 8, bottom: 8, containLabel: true },
      xAxis: { type: 'category', data: xs, axisLine: { show: false }, axisTick: { show: false }, axisLabel: AXIS_LABEL },
      yAxis: { type: 'category', data: ys, axisLine: { show: false }, axisTick: { show: false }, axisLabel: AXIS_LABEL, splitLine: { show: false } },
      visualMap: {
        min: 0,
        max: 100,
        calculable: false,
        orient: 'horizontal',
        right: 0,
        top: 0,
        itemWidth: 10,
        itemHeight: 60,
        textStyle: AXIS_LABEL,
        inRange: { color: ['#f2f7f8', '#9fc6cf', '#1b6c80'] },
      },
      series: [
        {
          type: 'heatmap',
          data: data.map((d) => [
            xs.indexOf(String(d[x] ?? '')),
            ys.indexOf(String(d[(spec.series as string) ?? 'series'] ?? '')),
            Number(d[y] ?? 0),
          ]),
          itemStyle: { borderColor: '#fff', borderWidth: 2 },
        },
      ],
    }
  }

  const isLine = spec.type === 'line'
  return {
    ...base,
    xAxis: {
      type: 'category',
      data: data.map((d) => String(d[x] ?? '')),
      axisLine: { lineStyle: { color: '#e8eaec' } },
      axisTick: { show: false },
      axisLabel: { ...AXIS_LABEL, interval: data.length > 8 ? 'auto' : 0 },
    },
    yAxis: {
      type: 'value',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: GRID },
      axisLabel: { ...AXIS_LABEL, formatter: unit ? `{value}${unit}` : '{value}' },
      splitNumber: 4,
    },
    series: [
      isLine
        ? {
            type: 'line',
            smooth: false,
            symbol: 'circle',
            symbolSize: 5,
            showSymbol: data.length <= 14,
            lineStyle: { width: 2, color: '#1b6c80' },
            itemStyle: { color: '#1b6c80' },
            areaStyle: { color: 'rgba(27,108,128,0.06)' },
            data: data.map((d) => Number(d[y] ?? 0)),
          }
        : {
            type: 'bar',
            barMaxWidth: 34,
            itemStyle: { color: '#1b6c80', borderRadius: [3, 3, 0, 0] },
            data: data.map((d) => Number(d[y] ?? 0)),
          },
    ],
  }
}

export default function Chart({ spec, data, height = 260, option, emptyText }: ChartProps) {
  const ref = useRef<HTMLDivElement | null>(null)
  const inst = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    if (!ref.current) return
    if (!inst.current) inst.current = echarts.init(ref.current, undefined, { renderer: 'svg' })
    const handler = () => inst.current?.resize()
    window.addEventListener('resize', handler)
    const ro = new ResizeObserver(handler)
    ro.observe(ref.current)
    return () => {
      window.removeEventListener('resize', handler)
      ro.disconnect()
    }
  }, [])

  useEffect(() => {
    if (!inst.current) return
    if (!data || data.length === 0) {
      inst.current.clear()
      return
    }
    inst.current.setOption(option ?? buildOption(spec, data), true)
  }, [spec, data, option])

  if (!data || data.length === 0) {
    return (
      <div style={{ height, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div className="empty" style={{ width: '100%' }}>
          {emptyText ?? '当前范围内没有数据'}
        </div>
      </div>
    )
  }

  return <div ref={ref} style={{ width: '100%', height }} />
}

/** 供页面直接构造多系列折线图用 */
export function multiLineOption(
  categories: string[],
  series: { name: string; data: number[]; color?: string }[],
  unit = '',
): echarts.EChartsOption {
  return {
    animationDuration: 420,
    grid: { left: 8, right: 16, top: 28, bottom: 4, containLabel: true },
    legend: {
      top: 0,
      left: 0,
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: '#5d5f60', fontSize: 12 },
    },
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#fff',
      borderColor: '#e8eaec',
      borderWidth: 1,
      textStyle: { color: '#131416', fontSize: 12 },
    },
    xAxis: {
      type: 'category',
      data: categories,
      axisLine: { lineStyle: { color: '#e8eaec' } },
      axisTick: { show: false },
      axisLabel: AXIS_LABEL,
    },
    yAxis: {
      type: 'value',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: GRID },
      axisLabel: { ...AXIS_LABEL, formatter: unit ? `{value}${unit}` : '{value}' },
      splitNumber: 4,
    },
    series: series.map((s) => ({
      name: s.name,
      type: 'line' as const,
      smooth: false,
      symbol: 'circle',
      symbolSize: 4,
      showSymbol: categories.length <= 14,
      lineStyle: { width: 2, color: s.color ?? '#1b6c80' },
      itemStyle: { color: s.color ?? '#1b6c80' },
      data: s.data,
    })),
  }
}
