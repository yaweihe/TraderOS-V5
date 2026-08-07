<script setup lang="ts">
import * as echarts from 'echarts'
import { nextTick, onMounted, ref } from 'vue'
import { api } from '../api'

type Stock = { id: number; market: string; symbol: string; name: string }
type QuoteEnvelope = {
  data: { symbol: string; price: string; changePercent: string; volume: number }
  evidence: { source: string; fallbackUsed: boolean; observedAt: string }
  quality: { overall: number; decisionAllowed: boolean }
}

const stocks = ref<Stock[]>([])
const selected = ref<Stock>()
const quote = ref<QuoteEnvelope>()
const loading = ref(false)
const chartEl = ref<HTMLDivElement>()

function logout() {
  localStorage.removeItem('accessToken')
  location.assign('/login')
}

async function loadStock(stock: Stock) {
  selected.value = stock
  loading.value = true
  try {
    const [quoteResponse, lineResponse] = await Promise.all([
      api.get(`/market-data/${stock.symbol}/quote`),
      api.get(`/market-data/${stock.symbol}/klines`, { params: { period: '1d', limit: 60 } }),
    ])
    quote.value = quoteResponse.data.data
    await nextTick()
    const rows = lineResponse.data.data.data
    echarts.init(chartEl.value!).setOption({
      animation: false,
      grid: { left: 48, right: 16, top: 24, bottom: 36 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: rows.map((row: any) => row.timestamp.slice(5, 10)), axisLine: { lineStyle: { color: '#35445c' } } },
      yAxis: { scale: true, splitLine: { lineStyle: { color: '#18243a' } } },
      series: [{ type: 'line', showSymbol: false, data: rows.map((row: any) => row.close), lineStyle: { color: '#2f8cff', width: 2 }, areaStyle: { color: 'rgba(47,140,255,.08)' } }],
    })
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  const response = await api.get('/watchlist')
  stocks.value = response.data.data
  if (stocks.value.length) await loadStock(stocks.value[0])
})
</script>

<template>
  <div class="terminal-shell">
    <header class="topbar">
      <div><strong>TraderOS</strong><span> V5.0</span></div>
      <div class="market-clock">中国市场 · 模拟数据</div>
      <button class="logout" @click="logout">退出</button>
    </header>
    <aside class="sidebar">
      <p class="nav-title">自选股票</p>
      <button v-for="stock in stocks" :key="stock.id" :class="['stock-row', { active: selected?.id === stock.id }]" @click="loadStock(stock)">
        <span><b>{{ stock.name }}</b><small>{{ stock.symbol }}</small></span><i>›</i>
      </button>
    </aside>
    <main class="dashboard" v-loading="loading">
      <section class="headline">
        <div><p class="eyebrow">MARKET OVERVIEW</p><h1>{{ selected?.name || '—' }} <small>{{ selected?.symbol }}</small></h1></div>
        <div v-if="quote" class="price"><strong>{{ quote.data.price }}</strong><span>+{{ quote.data.changePercent }}%</span></div>
      </section>
      <section class="metric-grid">
        <article><label>市场权限</label><strong class="warning">观察</strong><small>Phase 1 尚未启用规则引擎</small></article>
        <article><label>数据质量</label><strong>{{ quote ? Math.round(quote.quality.overall * 100) : 0 }}%</strong><small>{{ quote?.quality.decisionAllowed ? '数据可用于分析' : '数据不足' }}</small></article>
        <article><label>当前数据源</label><strong class="source">{{ quote?.evidence.source || '—' }}</strong><small>{{ quote?.evidence.fallbackUsed ? '已自动降级' : '主数据源正常' }}</small></article>
      </section>
      <section class="chart-card"><div class="card-title"><b>价格走势</b><span>日线 · 60</span></div><div ref="chartEl" class="chart"></div></section>
      <section class="notice"><b>风险提示</b><span>当前展示 fixture 模拟行情，仅用于系统验收，不构成任何投资建议。</span></section>
    </main>
  </div>
</template>
