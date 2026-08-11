<script setup lang="ts">
import * as echarts from 'echarts'
import { nextTick, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'

type Stock = { id: number; market: string; symbol: string; name: string }
type ManagedUser = { id: number; username: string; status: string; roles: string[]; createdAt: string; currentUser: boolean }
type CurrentUser = { id: number; username: string; status: string; roles: string[] }
type QuoteEnvelope = {
  data: { symbol: string; price: string; changePercent: string; volume: number }
  evidence: { source: string; fallbackUsed: boolean; observedAt: string }
  quality: { overall: number; decisionAllowed: boolean }
}

const stocks = ref<Stock[]>([])
const planStockOptions = ref<Stock[]>([])
const recordStockOptions = ref<Stock[]>([])
const selected = ref<Stock>()
const planStockId = ref<number>()
const recordStockId = ref<number>()
const quote = ref<QuoteEnvelope>()
const dataQuality = ref<any>()
const dataQualityLoading = ref(false)
const loading = ref(false)
const chartEl = ref<HTMLDivElement>()
const chartPeriod = ref<'5m' | '15m' | '2h' | '1d'>('1d')
const chartLoading = ref(false)
const chartRows = ref<any[]>([])
const activePanel = ref<'market' | 'analysis' | 'trades' | 'review' | 'profile' | 'strategy' | 'users'>('market')
const analysis = ref<any>()
const analysisHistory = ref<any[]>([])
const plans = ref<any[]>([])
const records = ref<any[]>([])
const duplicateTradeGroups = ref<any[]>([])
const duplicateTradesLoading = ref(false)
const stats = ref({ tradeCount: 0, buyAmount: 0, sellAmount: 0, totalFee: 0 })
const planForm = reactive({ tradeType: 'SWING', thesis: '', targetPrice: '', stopPrice: '', plannedPositionPct: 10 })
const recordForm = reactive({ side: 'BUY', price: '', quantity: '', fee: 0, note: '' })
const planCreating = ref(false)
const recordCreating = ref(false)
const screenshotFiles = ref<any[]>([])
const importResult = ref<any>()
const importHistory = ref<any[]>([])
const importDetails = ref<Record<number, any>>({})
const importing = ref(false)
const holdingFiles = ref<any[]>([])
const holdingCapturedAt = ref(`${new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)}T15:30:00`)
const holdingImportResult = ref<any>()
const holdingImporting = ref(false)
const holdingSnapshots = ref<any[]>([])
const reviewDate = ref(new Date().toISOString().slice(0, 10))
const reviewPeriod = ref<'daily' | 'weekly' | 'monthly'>('daily')
const dailyReview = ref<any>()
const reviewHistory = ref<any[]>([])
const reviewLoading = ref(false)
const tradingProfile = ref<any>()
const profileLoading = ref(false)
const tradePairsExpanded = ref(false)
const crossDayPairsExpanded = ref(false)
const timingExpanded = ref(false)
const watchlistDialogVisible = ref(false)
const watchlistOptions = ref<Stock[]>([])
const watchlistSearchId = ref<number>()
const stockSyncing = ref(false)
const stockSyncStatus = ref<any>()
const isAdmin = ref(currentUserIsAdmin())
const currentUser = ref<CurrentUser>()
const managedUsers = ref<ManagedUser[]>([])
const userCreating = ref(false)
const createUserForm = reactive({ username: '', password: '', admin: false })
const strategies = ref<any[]>([])
const selectedStrategy = ref<any>()
const strategyName = ref('稳健波段策略')
const strategyJson = ref(JSON.stringify({
  key: 'balanced-swing', version: 1, minimumDataQuality: 0.65,
  indicators: [{ id: 'daily_range', plugin: 'normalized_range', timeframe: '1d', params: { window: 14 } }],
  dimensions: [{ id: 'stability', weight: 1, components: [{ indicator: 'daily_range', weight: 1, transform: { type: 'inverse_linear', min: 0.01, max: 0.18 } }] }],
  rules: [{ id: 'quality-gate', priority: 100, when: { fact: 'quality.overall', op: 'lt', value: 0.65 }, then: [{ action: 'block_conclusion', reason: 'insufficient_data' }] }],
}, null, 2))
const strategyValidation = ref<any>()
const strategySaving = ref(false)
const analysisStrategyId = ref<number>()
const strategyVersions = ref<any[]>([])
const strategyAudit = ref<any[]>([])
const strategySimulation = ref<any>()
const strategyDiff = ref<any[]>([])
const strategyFromVersion = ref<number>()
const strategyToVersion = ref<number>()

/** 安全读取本地角色快照，避免损坏的浏览器缓存阻断页面加载。 */
function currentUserIsAdmin() {
  try {
    const roles = JSON.parse(localStorage.getItem('roles') || '[]')
    return Array.isArray(roles) && roles.includes('ADMIN')
  } catch {
    return false
  }
}

const strategyTermLabels: Record<string, string> = {
  environment: '环境趋势', structure: '结构状态', trigger: '短线触发', momentum: '动量',
  volume: '量能', stability: '稳定性', discipline: '执行纪律', trend: '趋势', direction: '方向',
  continuation: '趋势延续', execution: '执行位置', environment_gate: '环境门控',
  structure_gate: '结构门控', trigger_gate: '触发门控', volume_confirmation: '量能确认',
  entry: '入场位置', precision: '精细择时', structure_roc: '结构周期动量',
  structure_ma99: '价格相对 MA99', structure_ma128: '价格相对 MA128',
  structure_ma225: '价格相对 MA225', entry_near_ma5: '入场价距 MA5',
  entry_near_ma20: '入场价距 MA20', entry_near_ma99: '入场价距 MA99',
  entry_near_ma225: '入场价距 MA225', entry_ma_spread: '短中均线收敛度',
  entry_volume_ratio: '入场量能比', precision_near_ma5: '精细周期价距 MA5',
  precision_near_ma20: '精细周期价距 MA20',
}

const strategyRuleLabels: Record<string, string> = {
  'block-low-quality': '数据质量不足时阻断',
  'block-below-long-support': '跌破长期均线支撑时阻断',
  'observe-on-convergence': '均线收敛时保持观察',
  'allow-plan-on-up-structure': '结构向上时允许制定计划',
  'limit-position-without-volume-confirmation': '缺少量能确认时限制仓位',
}

function strategyTerm(value: string) {
  return strategyTermLabels[value] || value
}

function strategyRule(value: string) {
  return strategyRuleLabels[value] || value
}

function permissionText(value: unknown) {
  if (typeof value !== 'string') return '无'
  return ({ OBSERVE: '观察', PLAN_ALLOWED: '允许制定计划', BLOCKED: '阻断结论' } as Record<string, string>)[value] || value
}

function trendText(value: string) {
  return ({ UP: '上行', DOWN: '下行', SIDEWAYS: '震荡' } as Record<string, string>)[value] || value
}

/** 将行情源返回的涨跌幅统一格式化为带方向的两位百分比。 */
function formatChangePercent(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '—'
  const normalized = Math.abs(numeric) < 0.005 ? 0 : numeric
  return `${normalized > 0 ? '+' : ''}${normalized.toFixed(2)}%`
}

function actionText(action: any) {
  const labels: Record<string, string> = {
    block_conclusion: '阻断分析结论', set_permission: '设置许可',
    reduce_confidence: '降低置信度', limit_position: '限制仓位',
  }
  const value = action.value == null ? '' : `：${action.action === 'set_permission' ? permissionText(action.value) : action.value}`
  return `${labels[action.action] || action.action}${value}${action.reason ? `（${action.reason}）` : ''}`
}

function simulationConclusion(result: any) {
  if (result.status !== 'COMPLETED') return '数据质量未通过，当前结果不能用于形成策略结论。'
  if (result.permission === 'BLOCKED') return '命中了高优先级风险阻断规则，本次模拟不形成操作依据。'
  if (result.permission === 'PLAN_ALLOWED') return '指标和风险规则满足当前草稿条件，允许进入交易计划评估，但不等于买入建议。'
  if (result.riskAdjustments?.length) return '命中了限制性规则，因此维持观察；请查看下方规则考量。'
  return '综合评分已完成，但没有规则明确授予“允许制定计划”，系统按安全默认值维持观察。'
}

async function logout() {
  try {
    await api.post('/auth/logout')
  } finally {
    localStorage.removeItem('accessToken')
    localStorage.removeItem('roles')
    location.assign('/login')
  }
}

/** 从服务端读取当前令牌实际身份，并同步页面权限显示。 */
async function loadCurrentUser() {
  currentUser.value = (await api.get('/users/me')).data.data
  isAdmin.value = currentUser.value?.roles.includes('ADMIN') || false
}

/** 加载管理员可见的用户清单。 */
async function loadUsers() {
  activePanel.value = 'users'
  managedUsers.value = (await api.get('/admin/users')).data.data
}

/** 加载当前用户近 90 日成交画像，不混入其他账号数据。 */
async function loadTradingProfile() {
  activePanel.value = 'profile'
  profileLoading.value = true
  try {
    tradingProfile.value = (await api.get('/trading-profile')).data.data
  } catch (error: any) {
    ElMessage.error(error.response?.data?.message || '交易画像加载失败')
  } finally {
    profileLoading.value = false
  }
}

function disciplineText(value: string) {
  return ({ GOOD: '计划执行良好', NEEDS_ATTENTION: '计划纪律需关注', WEAK: '计划纪律偏弱' } as Record<string, string>)[value] || value
}

function activityText(value: string) {
  return ({ HIGH: '高频', MODERATE: '适中', LOW: '低频' } as Record<string, string>)[value] || value
}

async function createUser() {
  if (!createUserForm.username || createUserForm.password.length < 8) {
    ElMessage.warning('请输入用户名和至少 8 位初始密码')
    return
  }
  userCreating.value = true
  try {
    await api.post('/admin/users', createUserForm)
    Object.assign(createUserForm, { username: '', password: '', admin: false })
    await loadUsers()
    ElMessage.success('用户已创建')
  } catch (error: any) {
    ElMessage.error(error.response?.data?.message || '创建用户失败')
  } finally {
    userCreating.value = false
  }
}

async function updateUserStatus(user: ManagedUser) {
  const status = user.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  await ElMessageBox.confirm(`确认${status === 'ACTIVE' ? '启用' : '停用'}用户 ${user.username}？`, '账号状态')
  await api.patch(`/admin/users/${user.id}/status`, { status })
  await loadUsers()
  ElMessage.success('账号状态已更新')
}

async function updateUserAdmin(user: ManagedUser, value: string | number | boolean) {
  const admin = Boolean(value)
  try {
    await api.put(`/admin/users/${user.id}/roles`, { roles: admin ? ['USER', 'ADMIN'] : ['USER'] })
    await loadUsers()
    ElMessage.success('用户角色已更新，将在下次令牌刷新后生效')
  } catch (error: any) {
    ElMessage.error(error.response?.data?.message || '更新角色失败')
  }
}

async function resetUserPassword(user: ManagedUser) {
  const result = await ElMessageBox.prompt(`为 ${user.username} 设置新密码`, '重置密码', {
    inputType: 'password', inputPattern: /^.{8,72}$/, inputErrorMessage: '密码长度需要为 8 至 72 位',
  })
  await api.put(`/admin/users/${user.id}/password`, { password: result.value })
  ElMessage.success('密码已重置，该用户的刷新令牌已撤销')
}

async function loadStrategies() {
  activePanel.value = 'strategy'
  strategies.value = (await api.get('/strategies')).data.data
}

async function openAnalysis() {
  activePanel.value = 'analysis'
  if (selected.value) await loadAnalysisHistory(selected.value.symbol)
  strategies.value = (await api.get('/strategies')).data.data
  if (analysisStrategyId.value == null) {
    analysisStrategyId.value = strategies.value.find(item => item.latestVersion > 0)?.id
  }
}

async function selectStrategy(item: any) {
  const [detail, versions, audit] = await Promise.all([
    api.get(`/strategies/${item.id}`), api.get(`/strategies/${item.id}/versions`),
    api.get(`/strategies/${item.id}/audit`),
  ])
  selectedStrategy.value = detail.data.data
  strategyVersions.value = versions.data.data
  strategyAudit.value = audit.data.data
  strategyName.value = selectedStrategy.value.name
  strategyJson.value = JSON.stringify(selectedStrategy.value.draftJson, null, 2)
  strategyValidation.value = undefined
  strategySimulation.value = undefined
  strategyDiff.value = []
  strategyToVersion.value = strategyVersions.value[0]?.versionNo
  strategyFromVersion.value = strategyVersions.value[1]?.versionNo
}

function parseStrategyConfig() {
  try { return JSON.parse(strategyJson.value) }
  catch { ElMessage.error('策略配置不是合法 JSON'); return undefined }
}

async function saveStrategy() {
  const config = parseStrategyConfig()
  if (!config) return
  strategySaving.value = true
  try {
    const response = selectedStrategy.value
      ? await api.put(`/strategies/${selectedStrategy.value.id}/draft`, { name: strategyName.value, config })
      : await api.post('/strategies', { name: strategyName.value, config })
    selectedStrategy.value = response.data.data
    await loadStrategies()
    ElMessage.success('策略草稿已保存')
  } finally { strategySaving.value = false }
}

async function validateStrategy() {
  if (!selectedStrategy.value) return ElMessage.warning('请先保存策略草稿')
  strategyValidation.value = (await api.post(`/strategies/${selectedStrategy.value.id}/validate`)).data.data
  strategyValidation.value.valid ? ElMessage.success('策略校验通过') : ElMessage.warning('策略校验未通过')
}

async function publishStrategy() {
  if (!selectedStrategy.value) return ElMessage.warning('请先保存策略草稿')
  try {
    const version = (await api.post(`/strategies/${selectedStrategy.value.id}/publish`)).data.data
    await loadStrategies()
    await selectStrategy(selectedStrategy.value)
    ElMessage.success(`策略 v${version.versionNo} 已发布`)
  } catch { ElMessage.error('发布失败，请先检查策略校验结果') }
}

function newStrategy() {
  selectedStrategy.value = undefined
  strategyName.value = '新策略'
  strategyValidation.value = undefined
  strategyVersions.value = []
  strategyAudit.value = []
  strategySimulation.value = undefined
  strategyDiff.value = []
}

async function simulateStrategy() {
  if (!selectedStrategy.value || !selected.value) return ElMessage.warning('请先选择策略和标的')
  strategySimulation.value = (await api.post(`/strategies/${selectedStrategy.value.id}/simulate`, undefined,
    { params: { symbol: selected.value.symbol } })).data.data
  strategyAudit.value = (await api.get(`/strategies/${selectedStrategy.value.id}/audit`)).data.data
  ElMessage.success('草稿模拟运行完成，未写入正式分析历史')
}

async function compareStrategyVersions() {
  if (!selectedStrategy.value || strategyFromVersion.value == null || strategyToVersion.value == null) return
  strategyDiff.value = (await api.get(`/strategies/${selectedStrategy.value.id}/diff`, {
    params: { fromVersion: strategyFromVersion.value, toVersion: strategyToVersion.value },
  })).data.data
}

async function rollbackStrategy(version: number) {
  if (!selectedStrategy.value) return
  await ElMessageBox.confirm(`将 v${version} 复制并发布为新版本，历史版本不会被修改。`, '确认回滚')
  const result = (await api.post(`/strategies/${selectedStrategy.value.id}/versions/${version}/rollback`)).data.data
  await loadStrategies()
  await selectStrategy(selectedStrategy.value)
  ElMessage.success(`已基于 v${version} 发布 v${result.versionNo}`)
}

async function loadWatchlist() {
  stocks.value = (await api.get('/watchlist')).data.data
}

async function openWatchlistDialog() {
  watchlistDialogVisible.value = true
  const [, latest] = await Promise.all([
    searchWatchlistStocks(''),
    api.get('/stocks/sync/latest'),
  ])
  stockSyncStatus.value = latest.data.data
}

async function searchWatchlistStocks(keyword: string) {
  watchlistOptions.value = (await api.get('/stocks', { params: { keyword } })).data.data
}

async function syncStockMaster() {
  stockSyncing.value = true
  try {
    const response = await api.post('/stocks/sync')
    stockSyncStatus.value = response.data.data
    await searchWatchlistStocks('')
    ElMessage.success(`已同步 ${response.data.data.fetchedCount} 只 A 股`)
  } catch {
    ElMessage.error('TDX 数据源暂不可用，现有股票主数据未受影响')
  } finally {
    stockSyncing.value = false
  }
}

function isWatched(stockId: number) {
  return stocks.value.some(stock => stock.id === stockId)
}

async function addToWatchlist(stock: Stock) {
  await api.post(`/watchlist/${stock.id}`)
  await loadWatchlist()
  ElMessage.success(`${stock.name}已加入自选`)
}

async function removeFromWatchlist(stock: Stock) {
  await api.delete(`/watchlist/${stock.id}`)
  await loadWatchlist()
  ElMessage.success(`${stock.name}已移出自选`)
}

async function loadStock(stock: Stock) {
  selected.value = stock
  void loadAnalysisHistory(stock.symbol)
  dataQuality.value = undefined
  void loadDataQuality(stock.symbol)
  // 左侧自选只提供默认值；用户仍可在计划或成交表单中改选任意主数据标的。
  planStockId.value = stock.id
  recordStockId.value = stock.id
  loading.value = true
  void loadKlines(stock.symbol, chartPeriod.value)
  try {
    const quoteResponse = await api.get(`/market-data/${stock.symbol}/quote`)
    quote.value = quoteResponse.data.data
  } finally {
    loading.value = false
  }
}

/** 切换周期时仅刷新 K 线，避免重复拉取报价和质量报告。 */
async function changeChartPeriod(value: string | number | boolean | undefined) {
  if (typeof value !== 'string' || !['5m', '15m', '2h', '1d'].includes(value)) return
  const period = value as '5m' | '15m' | '2h' | '1d'
  chartPeriod.value = period
  if (selected.value) await loadKlines(selected.value.symbol, period)
}

async function openMarket() {
  activePanel.value = 'market'
  await nextTick()
  renderChart(chartRows.value)
}

async function loadKlines(symbol: string, period: '5m' | '15m' | '2h' | '1d') {
  chartLoading.value = true
  try {
    const limit = period === '1d' ? 60 : 120
    const rows = (await api.get(`/market-data/${symbol}/klines`, { params: { period, limit } })).data.data.data
    if (selected.value?.symbol !== symbol || chartPeriod.value !== period) return
    chartRows.value = rows
    await nextTick()
    renderChart(rows)
  } catch {
    if (selected.value?.symbol === symbol && chartPeriod.value === period) {
      chartRows.value = []
      await nextTick()
      renderChart([])
      ElMessage.warning(`${capabilityLabel(`klines:${period}`)}行情暂不可用`)
    }
  } finally {
    if (selected.value?.symbol === symbol && chartPeriod.value === period) chartLoading.value = false
  }
}

/** 复用同一 ECharts 实例并绘制标准 OHLC 蜡烛图。 */
function renderChart(rows: any[]) {
  if (!chartEl.value) return
  const chart = echarts.getInstanceByDom(chartEl.value) || echarts.init(chartEl.value)
  chart.clear()
  if (!rows.length) {
    chart.setOption({ title: { text: '当前周期暂无可用行情', left: 'center', top: 'middle', textStyle: { color: '#71839c', fontSize: 14 } } })
    return
  }
  chart.setOption({
    animation: false,
    grid: { left: 58, right: 18, top: 24, bottom: 48 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
    xAxis: {
      type: 'category',
      data: rows.map((row: any) => chartPeriod.value === '1d'
        ? String(row.timestamp).slice(0, 10) : String(row.timestamp).replace('T', ' ').slice(5, 16)),
      axisLine: { lineStyle: { color: '#35445c' } },
    },
    yAxis: { scale: true, splitLine: { lineStyle: { color: '#18243a' } } },
    dataZoom: [{ type: 'inside', start: 0, end: 100 }, { type: 'slider', height: 16, bottom: 8 }],
    series: [{
      type: 'candlestick',
      data: rows.map((row: any) => [row.open, row.close, row.low, row.high]),
      itemStyle: { color: '#ef5350', color0: '#26a69a', borderColor: '#ef5350', borderColor0: '#26a69a' },
    }],
  })
}

/** 独立加载多周期质量报告，不阻塞报价和日线图表首屏。 */
async function loadDataQuality(symbol: string) {
  dataQualityLoading.value = true
  try {
    const report = (await api.get(`/data-quality/${symbol}`)).data.data
    if (selected.value?.symbol === symbol) dataQuality.value = report
  } catch {
    if (selected.value?.symbol === symbol) dataQuality.value = { capabilities: [], unavailable: true }
  } finally {
    if (selected.value?.symbol === symbol) dataQualityLoading.value = false
  }
}

function capabilityLabel(value: string) {
  return ({ quote: '实时报价', 'klines:5m': '5 分钟', 'klines:15m': '15 分钟',
    'klines:2h': '2 小时', 'klines:1d': '日线' } as Record<string, string>)[value] || value
}

async function searchPlanStocks(keyword: string) {
  planStockOptions.value = (await api.get('/stocks', { params: { keyword } })).data.data
}

async function searchRecordStocks(keyword: string) {
  recordStockOptions.value = (await api.get('/stocks', { params: { keyword } })).data.data
}

function stockLabel(stockId?: number) {
  const stock = planStockOptions.value.find(item => item.id === stockId)
    || recordStockOptions.value.find(item => item.id === stockId)
    || stocks.value.find(item => item.id === stockId)
  return stock ? `${stock.name}（${stock.symbol}）` : '请选择标的'
}

async function runAnalysis() {
  // 分析结果由后端持久化；前端只负责触发和展示解释链。
  if (!selected.value) return
  loading.value = true
  try {
    const response = await api.post(`/analyses/${selected.value.symbol}`, undefined,
      { params: analysisStrategyId.value == null ? {} : { strategyId: analysisStrategyId.value } })
    analysis.value = response.data.data
    await loadAnalysisHistory(selected.value.symbol)
    ElMessage.success('分析完成，结果已保存')
  } finally { loading.value = false }
}

async function loadAnalysisDetail(id: number) {
  analysis.value = (await api.get(`/analyses/${id}`)).data.data
}

/** 最近分析始终按当前标的和当前用户过滤。 */
async function loadAnalysisHistory(symbol: string) {
  const rows = (await api.get(`/stocks/${symbol}/analyses`)).data.data
  if (selected.value?.symbol === symbol) analysisHistory.value = rows
}

async function replayAnalysis() {
  if (!analysis.value?.analysisId) return
  loading.value = true
  try {
    analysis.value = (await api.post(`/analyses/${analysis.value.analysisId}/replay`)).data.data
    if (selected.value) await loadAnalysisHistory(selected.value.symbol)
    ElMessage.success('已使用原策略与原行情快照完成确定性重放')
  } catch (error: any) {
    if (error.response?.status === 422) ElMessage.warning('这条旧记录没有输入快照，无法确定性重放')
    else ElMessage.error('分析重放失败')
  } finally {
    loading.value = false
  }
}

async function loadTrades() {
  // 并行刷新计划、成交、聚合统计与 OCR 历史，数据均由服务端按用户隔离。
  const [planResponse, recordResponse, statsResponse, importResponse] = await Promise.all([
    api.get('/trade-plans'), api.get('/trade-records'), api.get('/trade-records/stats'), api.get('/trade-records/imports'),
  ])
  plans.value = planResponse.data.data
  records.value = recordResponse.data.data
  stats.value = statsResponse.data.data
  importHistory.value = importResponse.data.data
}

/** 检查字段完全一致的历史成交；检测本身不会修改任何记录。 */
async function loadDuplicateTrades() {
  duplicateTradesLoading.value = true
  try {
    duplicateTradeGroups.value = (await api.get('/trade-records/integrity/duplicates')).data.data
    if (!duplicateTradeGroups.value.length) ElMessage.success('未发现可安全合并的重复成交')
  } finally {
    duplicateTradesLoading.value = false
  }
}

/** 仅在用户二次确认后合并整组完全重复成交，服务端负责保留审计快照。 */
async function mergeDuplicateTrades(group: any) {
  await ElMessageBox.confirm(
    `将保留成交 #${group.canonicalId}，合并其余 ${group.duplicateIds.length} 条完全重复记录。OCR 与附件关联会迁移，是否继续？`,
    '确认合并重复成交', { type: 'warning', confirmButtonText: '确认合并', cancelButtonText: '取消' },
  )
  await api.post('/trade-records/integrity/merge', {
    canonicalId: group.canonicalId,
    duplicateIds: group.duplicateIds,
  })
  await loadTrades()
  duplicateTradeGroups.value = (await api.get('/trade-records/integrity/duplicates')).data.data
  ElMessage.success(`已安全合并 ${group.duplicateIds.length} 条重复成交`)
}

async function loadImportHistory() {
  importHistory.value = (await api.get('/trade-records/imports')).data.data
}

/** 恢复某批 OCR 的完整多笔结果，待确认批次可继续编辑并提交。 */
async function openImportDetail(importId: number) {
  if (importDetails.value[importId]) return
  const detail = (await api.get(`/trade-records/imports/${importId}`)).data.data
  importDetails.value = { ...importDetails.value, [importId]: detail }
}

function toggleImportDetail(event: Event, importId: number) {
  if (event.currentTarget instanceof HTMLDetailsElement && event.currentTarget.open) {
    void openImportDetail(importId)
  }
}

async function createPlan() {
  if (planCreating.value) return
  if (!planStockId.value || !planForm.thesis || !planForm.stopPrice) return ElMessage.warning('请选择标的并填写交易逻辑和止损价格')
  planCreating.value = true
  try {
    await api.post('/trade-plans', { stockId: planStockId.value, analysisResultId: null, ...planForm }, { headers: { 'Idempotency-Key': crypto.randomUUID() } })
    planForm.thesis = ''; planForm.targetPrice = ''; planForm.stopPrice = ''
    await loadTrades(); ElMessage.success('交易计划已创建')
  } finally { planCreating.value = false }
}

async function createRecord() {
  if (recordCreating.value) return
  // 手工录入与 OCR 导入共享同一成交模型，便于统一统计和每日复盘。
  if (!recordStockId.value || !recordForm.price || !recordForm.quantity) return ElMessage.warning('请选择标的并填写成交价格和数量')
  recordCreating.value = true
  try {
    await api.post('/trade-records', {
      stockId: recordStockId.value, tradePlanId: null, ...recordForm,
      tradedAt: new Date().toISOString().slice(0, 19),
    }, { headers: { 'Idempotency-Key': crypto.randomUUID() } })
    recordForm.price = ''; recordForm.quantity = ''; recordForm.note = ''
    await loadTrades(); ElMessage.success('成交记录已保存')
  } finally { recordCreating.value = false }
}

async function importScreenshots() {
  if (!screenshotFiles.value.length) return ElMessage.warning('请选择交易截图')
  const form = new FormData()
  screenshotFiles.value.forEach(item => form.append('files', item.raw))
  importing.value = true
  try {
    const response = await api.post('/trade-records/imports', form)
    importResult.value = response.data.data
    if (!Array.isArray(importResult.value.trades) || !importResult.value.trades.length) {
      importResult.value.trades = [{ ...importResult.value.fields }]
    }
    if (importResult.value.status === 'AUTO_SAVED') {
      screenshotFiles.value = []
      await loadTrades()
      const count = importResult.value.tradeRecordIds?.length || 1
      ElMessage.success(`截图识别成功，已自动保存 ${count} 笔成交`)
    } else if (importResult.value.status === 'DUPLICATE') {
      screenshotFiles.value = []
      await loadTrades()
      ElMessage.info('这组截图已经导入过，不会重复记账')
    } else {
      await loadImportHistory()
      ElMessage.warning('部分字段需要确认后保存')
    }
  } catch (error: any) {
    if (error.response?.status === 409) ElMessage.warning('这组截图已经导入过，不会重复记账')
    else ElMessage.error('截图识别失败，请稍后重试或手工录入')
  } finally { importing.value = false }
}

async function confirmImport() {
  const invalidIndex = importResult.value.trades.findIndex((trade: any) =>
    !/^\d{6}$/.test(String(trade.symbol || '')) || !String(trade.name || '').trim()
    || !trade.side || Number(trade.price) <= 0 || Number(trade.quantity) <= 0 || !trade.tradedAt)
  if (invalidIndex >= 0) return ElMessage.warning(`第 ${invalidIndex + 1} 笔成交存在无效字段，请检查后再保存`)
  try {
    const response = await api.post(`/trade-records/imports/${importResult.value.importId}/confirm`, { trades: importResult.value.trades })
    importResult.value.status = 'CONFIRMED'
    screenshotFiles.value = []
    await loadTrades()
    const duplicates = response.data.data.duplicateTradeCount || 0
    ElMessage.success(duplicates
      ? `已确认 ${importResult.value.trades.length} 笔，跳过 ${duplicates} 笔已有成交`
      : `已确认并保存 ${importResult.value.trades.length} 笔成交`)
  } catch (error: any) {
    if (error.response?.status === 422) ElMessage.error('存在无法匹配的证券代码或名称，请检查提示行')
    else throw error
  }
}

async function importHoldingSnapshot() {
  const file = holdingFiles.value[0]?.raw
  if (!file) return ElMessage.warning('请选择持仓截图')
  const form = new FormData()
  form.append('file', file)
  form.append('capturedAt', holdingCapturedAt.value)
  holdingImporting.value = true
  try {
    const response = await api.post('/holding-snapshots/imports', form)
    holdingImportResult.value = response.data.data
    holdingFiles.value = []
    await loadHoldingSnapshots()
    if (holdingImportResult.value.status === 'DUPLICATE') ElMessage.info('这张持仓截图已经导入过')
    else ElMessage.success(`持仓快照已保存，共识别 ${holdingImportResult.value.positionCount} 项持仓`)
  } catch (error: any) {
    if (error.response?.status === 422) ElMessage.warning('持仓表格字段缺失或识别置信度过低，请确认截图清晰且包含完整表头和持仓行')
    else ElMessage.error('持仓截图识别失败，请稍后重试')
  } finally { holdingImporting.value = false }
}

async function loadHoldingSnapshots() {
  holdingSnapshots.value = (await api.get('/holding-snapshots')).data.data
}

async function generateDailyReview() {
  reviewLoading.value = true
  try {
    dailyReview.value = (await api.post(`/reviews/${reviewPeriod.value}`, null, { params: { date: reviewDate.value } })).data.data
    resetReviewSections()
    reviewHistory.value = (await api.get(`/reviews/${reviewPeriod.value}/history`)).data.data
    ElMessage.success('复盘已生成并保存')
  } finally { reviewLoading.value = false }
}

async function loadDailyReview(date: string) {
  reviewDate.value = date
  dailyReview.value = (await api.get(`/reviews/${reviewPeriod.value}`, { params: { date } })).data.data
  resetReviewSections()
}

async function changeReviewPeriod(period: 'daily' | 'weekly' | 'monthly') {
  reviewPeriod.value = period
  dailyReview.value = undefined
  resetReviewSections()
  reviewHistory.value = (await api.get(`/reviews/${period}/history`)).data.data
}

function resetReviewSections() {
  tradePairsExpanded.value = false
  crossDayPairsExpanded.value = false
  timingExpanded.value = false
}

function itemTime(item: any, fields: string[]) {
  return Math.max(...fields.map(field => Date.parse(item[field]) || 0))
}

function groupedBySymbol(items: any[] = [], timeFields: string[]) {
  const groups = new Map<string, any[]>()
  for (const item of items) {
    const key = item.symbol || item.name
    groups.set(key, [...(groups.get(key) || []), item])
  }
  return [...groups.entries()].map(([symbol, rows]) => ({
    symbol,
    name: rows[0]?.name || symbol,
    latestAt: Math.max(...rows.map(row => itemTime(row, timeFields))),
    items: rows.sort((left, right) => itemTime(right, timeFields) - itemTime(left, timeFields)),
  })).sort((left, right) => right.latestAt - left.latestAt)
}

function visibleGroups(items: any[] = [], timeFields: string[], expanded = true, collapseThreshold = 0) {
  const groups = groupedBySymbol(items, timeFields)
  if (expanded || items.length <= collapseThreshold) return groups
  const visible = []
  let visibleCount = 0
  for (const group of groups) {
    if (visibleCount >= 5) break
    visible.push(group)
    visibleCount += group.items.length
  }
  return visible
}

function reviewLabel(value: string) {
  return ({ NORMAL_T: '正 T', REVERSE_T: '倒 T', PERIOD_CROSS_DAY: '区间跨日', SUCCESS: '成功', FAILED: '失败',
    GOOD_TIMING: '买卖点较好', CHASE_SUCCESS: '追涨成功', CHASE_FAILED: '追涨失败',
    STOP_EFFECTIVE: '有效止损', PANIC_SELL: '疑似杀跌', NEUTRAL: '中性',
    UNAVAILABLE: '行情不足', POSITION_UNAVAILABLE: '仓位数据不足', PLAN_EXCEEDED: '超过计划仓位',
    DAILY_OVERWEIGHT: '单日累计仓位偏重', OVERWEIGHT_TRADE: '单笔仓位过重',
    HIGH_CONCENTRATION: '个股集中度过高', HIGH_POSITION: '仓位偏高', MODERATE_POSITION: '仓位适中',
    CONTROLLED_POSITION: '仓位可控' } as Record<string, string>)[value] || value
}

function pairTimeline(pair: any) {
  return pair.type === 'REVERSE_T'
    ? `${pair.sellTime} 卖出 → ${pair.buyTime} 买入`
    : `${pair.buyTime} 买入 → ${pair.sellTime} 卖出`
}

function findingDetailText(item: any) {
  if (item.buyTime && item.sellTime) {
    return `${item.buyTime} 买入 → ${item.sellTime} 卖出 · ${item.quantity} 股 · 净盈亏 ${item.netProfit} 元`
  }
  const side = item.side === 'BUY' ? '买入' : '卖出'
  const ratios = [
    item.accountPositionPct == null ? null : `成交占总资产 ${item.accountPositionPct}%`,
    item.snapshotPositionPct == null ? null : `个股仓位 ${item.snapshotPositionPct}%`,
    item.positionLabel ? reviewLabel(item.positionLabel) : null,
  ].filter(Boolean).join(' · ')
  return `${item.tradedAt} ${side} · ${item.price} 元 · 金额 ${item.amount ?? '—'} 元${ratios ? ` · ${ratios}` : ''}`
}

function reviewScoreTitle() {
  return reviewPeriod.value === 'weekly' ? '本周操作评分' : reviewPeriod.value === 'monthly' ? '本月操作评分' : '今日操作评分'
}

onMounted(async () => {
  await loadCurrentUser()
  await loadWatchlist()
  await Promise.all([searchPlanStocks(''), searchRecordStocks('')])
  if (stocks.value.length) await loadStock(stocks.value[0])
  await Promise.all([loadTrades(), loadHoldingSnapshots(), api.get('/reviews/daily/history').then(response => { reviewHistory.value = response.data.data })])
})
</script>

<template>
  <div class="terminal-shell">
    <header class="topbar">
      <div><strong>TraderOS</strong><span> V5.0</span></div>
      <div class="market-clock">中国市场 · 多源行情</div>
      <div class="current-user"><b>{{ currentUser?.username || '—' }}</b><span>{{ currentUser?.roles.includes('ADMIN') ? '管理员' : '普通用户' }}</span></div>
      <button class="logout" @click="logout">退出</button>
    </header>
    <aside class="sidebar">
      <nav class="module-nav">
        <button :class="{ active: activePanel === 'market' }" @click="openMarket">市场终端</button>
        <button :class="{ active: activePanel === 'analysis' }" @click="openAnalysis">技术分析</button>
        <button :class="{ active: activePanel === 'trades' }" @click="activePanel = 'trades'">交易日志</button>
        <button :class="{ active: activePanel === 'review' }" @click="activePanel = 'review'">交易复盘</button>
        <button :class="{ active: activePanel === 'profile' }" @click="loadTradingProfile">交易画像</button>
        <button :class="{ active: activePanel === 'strategy' }" @click="loadStrategies">策略规则</button>
        <button v-if="isAdmin" :class="{ active: activePanel === 'users' }" @click="loadUsers">用户管理</button>
      </nav>
      <div class="nav-title watchlist-title"><span>自选股票</span><button title="添加自选" @click="openWatchlistDialog">＋</button></div>
      <button v-for="stock in stocks" :key="stock.id" :class="['stock-row', { active: selected?.id === stock.id }]" @click="loadStock(stock)">
        <span><b>{{ stock.name }}</b><small>{{ stock.symbol }}</small></span><i>›</i>
        <i class="remove-watch" title="移出自选" @click.stop="removeFromWatchlist(stock)">×</i>
      </button>
    </aside>
    <main class="dashboard" v-loading="loading">
      <section class="headline">
        <div><p class="eyebrow">MARKET OVERVIEW</p><h1>{{ selected?.name || '—' }} <small>{{ selected?.symbol }}</small></h1></div>
        <div v-if="quote" class="price"><strong>{{ quote.data.price }}</strong><span>{{ formatChangePercent(quote.data.changePercent) }}</span></div>
      </section>
      <template v-if="activePanel === 'market'">
      <section class="metric-grid">
        <article><label>市场权限</label><strong class="warning">观察</strong><small>详细许可以当前策略分析结果为准</small></article>
        <article><label>数据质量</label><strong>{{ quote ? Math.round(quote.quality.overall * 100) : 0 }}%</strong><small>{{ quote?.quality.decisionAllowed ? '数据可用于分析' : '数据不足' }}</small></article>
        <article><label>当前数据源</label><strong class="source">{{ quote?.evidence.source || '—' }}</strong><small>{{ quote?.evidence.fallbackUsed ? '已自动降级' : '主数据源正常' }}</small></article>
      </section>
      <section class="history-card quality-card" v-loading="dataQualityLoading">
        <div class="review-section-title"><h3>行情数据质量</h3><span v-if="dataQuality">综合 {{ Math.round((dataQuality.overall || 0) * 100) }}% · {{ dataQuality.decisionAllowed ? '允许形成分析结论' : '仅供观察' }}</span></div>
        <p v-if="dataQuality?.unavailable" class="empty">质量报告暂不可用，报价与图表仍按各自结果展示。</p>
        <div v-else class="quality-capabilities">
          <article v-for="item in dataQuality?.capabilities || []" :key="item.capability" :class="{ unavailable: item.status !== 'AVAILABLE' }">
            <b>{{ capabilityLabel(item.capability) }}</b>
            <span>{{ item.status === 'AVAILABLE' ? item.source : '不可用' }}</span>
            <small v-if="item.status === 'AVAILABLE'">质量 {{ Math.round(item.quality.overall * 100) }}% · {{ item.fallbackUsed ? '已降级' : '首选源' }} · {{ item.stale ? '数据陈旧' : '时效正常' }}</small>
            <small v-else>上游未返回可用数据</small>
          </article>
        </div>
      </section>
      <section class="chart-card" v-loading="chartLoading"><div class="card-title"><b>价格走势</b><el-radio-group :model-value="chartPeriod" size="small" @change="changeChartPeriod"><el-radio-button value="5m">5分钟</el-radio-button><el-radio-button value="15m">15分钟</el-radio-button><el-radio-button value="2h">2小时</el-radio-button><el-radio-button value="1d">日线</el-radio-button></el-radio-group></div><div ref="chartEl" class="chart"></div></section>
      <section class="notice"><b>风险提示</b><span>{{ quote?.evidence.source === 'fixture-fallback' ? '当前为 fixture 模拟行情，不可用于真实分析。' : `当前行情来自 ${quote?.evidence.source || '未知'}${quote?.evidence.fallbackUsed ? '（已降级）' : ''}，仅供分析，不构成投资建议。` }}</span></section>
      </template>

      <template v-else-if="activePanel === 'analysis'">
        <section class="analysis-actions">
          <div><h2>可配置技术分析</h2><p>多周期指标、维度评分、风险门控与完整解释轨迹</p></div>
          <div class="analysis-strategy-select"><el-select v-model="analysisStrategyId" clearable placeholder="演示策略"><el-option v-for="item in strategies.filter(row => row.latestVersion > 0)" :key="item.id" :label="`${item.name}（v${item.latestVersion}）`" :value="item.id"/></el-select><el-button type="primary" :loading="loading" @click="runAnalysis">分析 {{ selected?.name }}</el-button></div>
        </section>
        <section v-if="analysis" class="analysis-result">
          <div class="analysis-result-actions"><span>分析记录 #{{ analysis.analysisId || '新生成' }}<small v-if="analysis.replayedFromId"> · 重放自 #{{ analysis.replayedFromId }}</small><small v-if="analysis.taskId"> · 任务 {{ analysis.taskId }}</small></span><el-button size="small" :disabled="!analysis.replayAvailable" @click="replayAnalysis">按原快照重放</el-button></div>
          <article class="score-orb"><small>综合评分</small><strong>{{ analysis.score }}</strong><span>{{ analysis.rating }} · 置信度 {{ Math.round(analysis.confidence * 100) }}%</span></article>
          <div class="dimension-list"><div v-for="item in analysis.dimensions" :key="item.id"><span>{{ item.id }}</span><el-progress :percentage="item.score" /></div></div>
          <div class="timeframes"><article v-for="item in analysis.multiTimeframe" :key="item.timeframe"><b>{{ item.timeframe }}</b><span :class="item.trend.toLowerCase()">{{ item.trend }}</span><small>{{ (item.strength * 100).toFixed(2) }}%</small></article></div>
          <div class="risk-permission"><b>风险许可：{{ analysis.permission }}</b><span>{{ analysis.positionLimitPct == null ? '未限制仓位' : `仓位上限 ${analysis.positionLimitPct}%` }}</span><small>命中 {{ analysis.riskAdjustments?.length || 0 }} 项风险修正</small></div>
          <details><summary>查看指标解释轨迹（{{ analysis.explanation.length }}项）</summary><pre>{{ JSON.stringify(analysis.explanation, null, 2) }}</pre></details>
          <details><summary>查看规则执行轨迹（{{ analysis.ruleExecutionTrace?.length || 0 }}项）</summary><pre>{{ JSON.stringify(analysis.ruleExecutionTrace, null, 2) }}</pre></details>
        </section>
        <section class="history-card"><h3>{{ selected?.name || '当前标的' }} · 最近分析</h3><p v-if="!analysisHistory.length" class="empty">当前标的暂无分析记录</p><div v-for="item in analysisHistory" :key="item.id" class="history-row clickable" @click="loadAnalysisDetail(item.id)"><span>{{ item.name }} <small>{{ item.symbol }}</small></span><b>{{ item.decimalScore ?? '—' }} / {{ item.rating ?? '—' }}</b><time>{{ item.createdAt }}</time></div></section>
        <section class="notice"><b>说明</b><span>评分描述配置下的市场事实，不构成买卖建议或收益预测。</span></section>
      </template>

      <template v-else-if="activePanel === 'trades'">
        <section class="upload-card">
          <div><h3>上传交易截图</h3><p>最多 4 张，可包含多个标的；系统按证券名称和代码分组，同一详情页中的多笔成交会分别保存。</p></div>
          <el-upload v-model:file-list="screenshotFiles" drag multiple :limit="4" :auto-upload="false" accept="image/png,image/jpeg">
            <div class="upload-copy">拖入截图，或点击选择文件</div>
            <template #tip><small>PNG/JPEG，单张不超过 10MB；图片识别后不长期保存</small></template>
          </el-upload>
          <el-button type="primary" :loading="importing" :disabled="!screenshotFiles.length" @click="importScreenshots">识别并保存</el-button>
          <div v-if="importResult" class="ocr-result">
            <div><b>{{ importResult.status === 'AUTO_SAVED' ? '已自动保存' : importResult.status === 'CONFIRMED' ? '已确认保存' : importResult.status === 'DUPLICATE' ? '已导入' : '待确认' }}</b><span>置信度 {{ Math.round(importResult.confidence * 100) }}%</span></div>
            <div v-for="(trade, index) in importResult.trades" :key="`${trade.symbol}-${trade.tradedAt}-${index}`" class="ocr-trade-draft">
              <h4>第 {{ index + 1 }} 笔 · {{ trade.name || '待补充标的' }}</h4>
              <el-form label-position="top" :disabled="importResult.status !== 'NEEDS_CONFIRMATION'">
                <el-form-item label="证券代码"><el-input v-model="trade.symbol"/></el-form-item>
                <el-form-item label="证券名称"><el-input v-model="trade.name"/></el-form-item>
                <el-form-item label="方向"><el-select v-model="trade.side"><el-option label="买入" value="BUY"/><el-option label="卖出" value="SELL"/></el-select></el-form-item>
                <el-form-item label="成交时间"><el-input v-model="trade.tradedAt"/></el-form-item>
                <el-form-item label="价格"><el-input v-model="trade.price"/></el-form-item>
                <el-form-item label="数量"><el-input v-model="trade.quantity"/></el-form-item>
                <el-form-item label="成交金额"><el-input v-model="trade.amount" disabled/></el-form-item>
                <el-form-item label="交易手续费"><el-input v-model="trade.fee"/></el-form-item>
              </el-form>
            </div>
            <el-alert v-for="warning in importResult.warnings" :key="warning" :title="warning" type="warning" :closable="false"/>
            <el-button v-if="importResult.status === 'NEEDS_CONFIRMATION'" type="warning" @click="confirmImport">确认字段并保存</el-button>
          </div>
        </section>
        <section class="history-card">
          <h3>截图识别记录</h3>
          <p v-if="!importHistory.length" class="empty">暂无截图识别记录</p>
          <details v-for="batch in importHistory" :key="batch.importId" @toggle="toggleImportDetail($event, batch.importId)">
            <summary>导入 #{{ batch.importId }} · {{ batch.tradeCount }} 笔 · {{ batch.status === 'NEEDS_CONFIRMATION' ? '待确认' : batch.status === 'AUTO_SAVED' ? '自动保存' : '已确认' }} · 置信度 {{ Math.round(Number(batch.confidence) * 100) }}% · {{ batch.createdAt }} · 任务 {{ batch.taskId || '旧版未记录' }}</summary>
            <p v-if="!importDetails[batch.importId]" class="empty">正在加载识别详情…</p>
            <div v-else class="record-table-head"><span>操作</span><span>标的</span><span>价格 × 数量</span><span>成交时间</span></div>
            <div v-for="(trade, index) in importDetails[batch.importId]?.trades || []" :key="`${batch.importId}-${index}`" class="record-table-row"><span>{{ trade.side === 'BUY' ? '买入' : '卖出' }}</span><b>{{ trade.name }}（{{ trade.symbol }}）</b><span>{{ trade.price }} × {{ trade.quantity }}</span><time>{{ trade.tradedAt }}</time></div>
          </details>
        </section>
        <section class="upload-card">
          <div><h3>上传持仓快照</h3><p>建议上传交易日收盘后的最新快照，并选择截图实际生成时间。</p><el-date-picker v-model="holdingCapturedAt" type="datetime" value-format="YYYY-MM-DDTHH:mm:ss" placeholder="选择快照生成时间"/></div>
          <el-upload v-model:file-list="holdingFiles" drag :limit="1" :auto-upload="false" accept="image/png,image/jpeg">
            <div class="upload-copy">拖入持仓截图，或点击选择文件</div>
            <template #tip><small>截图需包含证券代码、名称、持仓数量、成本价、当前价和市值表头</small></template>
          </el-upload>
          <el-button type="primary" :loading="holdingImporting" :disabled="!holdingFiles.length" @click="importHoldingSnapshot">识别并保存持仓</el-button>
          <div v-if="holdingImportResult" class="ocr-result">
            <div><b>{{ holdingImportResult.status === 'DUPLICATE' ? '已导入' : '持仓快照已保存' }}</b><span>{{ holdingImportResult.positionCount }} 项持仓</span></div>
            <el-alert v-for="warning in holdingImportResult.warnings" :key="warning" :title="warning" type="warning" :closable="false"/>
          </div>
        </section>
        <section class="trade-stats"><article><small>成交笔数</small><strong>{{ stats.tradeCount }}</strong></article><article><small>买入成交金额</small><strong>{{ stats.buyAmount }}</strong></article><article><small>卖出成交金额</small><strong>{{ stats.sellAmount }}</strong></article><article><small>交易手续费合计</small><strong>{{ stats.totalFee }}</strong></article></section>
        <section class="history-card">
          <h3>持仓快照历史</h3>
          <p v-if="!holdingSnapshots.length" class="empty">暂无持仓快照</p>
          <details v-for="snapshot in holdingSnapshots" :key="snapshot.id">
            <summary>{{ snapshot.capturedAt }} · 总资产 {{ snapshot.totalAssets ?? '待补充' }}{{ snapshot.totalAssetsEstimated ? '（估算）' : '' }} · {{ snapshot.positions.length }} 项持仓 · 任务 {{ snapshot.taskId || '旧版未记录' }}</summary>
            <el-table :data="snapshot.positions" size="small">
              <el-table-column prop="symbol" label="代码" width="90"/>
              <el-table-column prop="name" label="名称" min-width="110"/>
              <el-table-column prop="quantity" label="持仓"/>
              <el-table-column prop="costPrice" label="成本价"/>
              <el-table-column prop="currentPrice" label="当前价"/>
              <el-table-column prop="marketValue" label="市值"/>
              <el-table-column prop="profitLoss" label="浮动盈亏"/>
              <el-table-column prop="holdingDays" label="持股天数">
                <template #default="scope">{{ scope.row.holdingDays ?? '待补充' }}</template>
              </el-table-column>
              <el-table-column prop="estimatedEntryDate" label="估算建仓日期" min-width="120">
                <template #default="scope">{{ scope.row.estimatedEntryDate ?? '待补充' }}</template>
              </el-table-column>
            </el-table>
          </details>
        </section>
        <section class="trade-grid">
          <article class="form-card"><h3>新建交易计划 · {{ stockLabel(planStockId) }}</h3><el-select v-model="planStockId" filterable remote reserve-keyword :remote-method="searchPlanStocks" placeholder="按代码或名称搜索全部股票"><el-option v-for="stock in planStockOptions" :key="stock.id" :label="`${stock.name}（${stock.symbol}）`" :value="stock.id"/></el-select><el-select v-model="planForm.tradeType"><el-option label="波段" value="SWING"/><el-option label="趋势" value="TREND"/><el-option label="低吸" value="PULLBACK"/></el-select><el-input v-model="planForm.thesis" type="textarea" :rows="3" placeholder="交易逻辑"/><el-input v-model="planForm.targetPrice" placeholder="目标价格（可选）"/><el-input v-model="planForm.stopPrice" placeholder="止损价格"/><el-input-number v-model="planForm.plannedPositionPct" :min="0.01" :max="100"/><el-button type="primary" :loading="planCreating" @click="createPlan">保存计划</el-button></article>
          <article class="form-card"><h3>手工成交记录 · {{ stockLabel(recordStockId) }}</h3><el-select v-model="recordStockId" filterable remote reserve-keyword :remote-method="searchRecordStocks" placeholder="按代码或名称搜索全部股票"><el-option v-for="stock in recordStockOptions" :key="stock.id" :label="`${stock.name}（${stock.symbol}）`" :value="stock.id"/></el-select><el-radio-group v-model="recordForm.side"><el-radio-button value="BUY">买入</el-radio-button><el-radio-button value="SELL">卖出</el-radio-button></el-radio-group><el-input v-model="recordForm.price" placeholder="成交价格"/><el-input v-model="recordForm.quantity" placeholder="成交数量"/><el-input-number v-model="recordForm.fee" :min="0"/><el-input v-model="recordForm.note" placeholder="备注（可选）"/><el-button type="primary" :loading="recordCreating" @click="createRecord">保存成交</el-button></article>
        </section>
        <section class="history-card"><h3>交易计划</h3><p v-if="!plans.length" class="empty">暂无计划</p><div v-for="group in groupedBySymbol(plans, ['createdAt'])" :key="group.symbol" class="symbol-group"><h4>{{ group.name }} <small>{{ group.symbol }} · {{ group.items.length }} 个计划</small></h4><div v-for="item in group.items" :key="item.id" class="history-row"><span>{{ item.tradeType }}<small>{{ item.thesis }}</small></span><b>止损 {{ item.stopPrice }}</b><time>仓位 {{ item.plannedPositionPct }}%</time></div></div></section>
        <section class="history-card"><div class="section-heading"><h3>成交记录</h3><el-button :loading="duplicateTradesLoading" @click="loadDuplicateTrades">检查重复成交</el-button></div><p v-if="!records.length" class="empty">暂无成交</p><div v-for="group in groupedBySymbol(records, ['tradedAt'])" :key="group.symbol" class="symbol-group"><h4>{{ group.name }} <small>{{ group.symbol }} · {{ group.items.length }} 笔成交</small></h4><div class="record-table-head"><span>操作</span><span>价格</span><span>数量</span><span>交易时间</span></div><div v-for="item in group.items" :key="item.id" class="record-table-row"><span>{{ item.side === 'BUY' ? '买入' : '卖出' }}</span><b>{{ item.price }}</b><span>{{ item.quantity }} 股</span><time>{{ item.tradedAt }}</time></div></div></section>
        <section v-if="duplicateTradeGroups.length" class="history-card integrity-card">
          <h3>待处理重复成交 <small>仅列出字段完全一致的记录</small></h3>
          <div v-for="group in duplicateTradeGroups" :key="group.canonicalId" class="integrity-row">
            <span>{{ group.name }}<small>{{ group.symbol }} · {{ group.side === 'BUY' ? '买入' : '卖出' }} · {{ group.tradedAt }}</small></span>
            <b>{{ group.price }} × {{ group.quantity }} · 费用 {{ group.fee }}</b>
            <span>共 {{ group.recordCount }} 条</span>
            <el-button type="warning" plain @click="mergeDuplicateTrades(group)">确认合并</el-button>
          </div>
        </section>
      </template>

      <template v-else-if="activePanel === 'review'">
        <section class="analysis-actions">
          <div><h2>AI 交易复盘</h2><p>按日、自然周或自然月汇总成交配对、费用、纪律和操作质量</p></div>
          <div><el-date-picker v-model="reviewDate" type="date" value-format="YYYY-MM-DD"/><el-button type="primary" :loading="reviewLoading" @click="generateDailyReview">生成复盘</el-button></div>
        </section>
        <el-radio-group :model-value="reviewPeriod" @change="changeReviewPeriod">
          <el-radio-button value="daily">每日复盘</el-radio-button>
          <el-radio-button value="weekly">每周复盘</el-radio-button>
          <el-radio-button value="monthly">每月复盘</el-radio-button>
        </el-radio-group>
        <template v-if="dailyReview">
          <section class="notice"><b>复盘区间</b><span>{{ dailyReview.reviewDate }} 至 {{ dailyReview.reviewEndDate }}</span></section>
          <section class="metric-grid">
            <article><label>成交笔数</label><strong>{{ dailyReview.inputFacts.tradeCount }}</strong><small>计划 {{ dailyReview.inputFacts.plannedTradeCount }} 笔</small></article>
            <article><label>T 操作净盈亏</label><strong>{{ dailyReview.result.metrics.tNetProfit ?? '0.00' }}</strong><small>成功率 {{ dailyReview.result.metrics.tSuccessRate ?? '0.0000' }}</small></article>
            <article><label>{{ reviewScoreTitle() }}</label><strong>{{ dailyReview.result.operationScore?.total ?? '—' }}</strong><small>{{ dailyReview.result.operationScore?.grade ?? '暂无评分' }}</small></article>
          </section>
          <section class="history-card"><h3>复盘摘要</h3><p>{{ dailyReview.result.summary }}</p></section>
          <section class="history-card"><div class="review-section-title"><h3>区间内成交配对</h3><el-button v-if="dailyReview.result.tradePairs?.length > 10" text @click="tradePairsExpanded = !tradePairsExpanded">{{ tradePairsExpanded ? '收起' : `展开全部（${dailyReview.result.tradePairs.length}）` }}⌄</el-button></div><p v-if="!dailyReview.result.tradePairs?.length" class="empty">没有可配对的区间买卖</p><div v-for="group in visibleGroups(dailyReview.result.tradePairs, ['buyTime', 'sellTime'], tradePairsExpanded, 10)" :key="group.symbol" class="symbol-group"><h4>{{ group.name }} <small>{{ group.symbol }} · {{ group.items.length }} 组配对</small></h4><div v-for="(pair, index) in group.items" :key="`${group.symbol}-${index}`" class="history-row"><span>{{ reviewLabel(pair.type) }}<small>{{ pairTimeline(pair) }}</small></span><b>{{ pair.quantity }} 股 · 净盈亏 {{ pair.netProfit }}</b><time>{{ reviewLabel(pair.result) }} · 费用 {{ pair.allocatedFee }}</time></div></div></section>
          <section class="history-card"><div class="review-section-title"><h3>跨日成交配对</h3><el-button v-if="dailyReview.result.crossDayPairs?.length > 10" text @click="crossDayPairsExpanded = !crossDayPairsExpanded">{{ crossDayPairsExpanded ? '收起' : `展开全部（${dailyReview.result.crossDayPairs.length}）` }}⌄</el-button></div><p v-if="!dailyReview.result.crossDayPairs?.length" class="empty">没有可匹配历史成本的跨日卖出</p><div v-for="group in visibleGroups(dailyReview.result.crossDayPairs, ['buyTime', 'sellTime'], crossDayPairsExpanded, 10)" :key="group.symbol" class="symbol-group"><h4>{{ group.name }} <small>{{ group.symbol }} · {{ group.items.length }} 组配对</small></h4><div v-for="(pair, index) in group.items" :key="`cross-${group.symbol}-${index}`" class="history-row"><span>隔日交易<small>{{ pair.buyTime }} 买入 → {{ pair.sellTime }} 卖出</small></span><b>{{ pair.quantity }} 股 · 净盈亏 {{ pair.netProfit }}</b><time>持有 {{ pair.holdingDays }} 天 · {{ reviewLabel(pair.result) }}</time></div></div></section>
          <section class="history-card"><div class="review-section-title"><h3>买卖点与行为分析</h3><el-button v-if="dailyReview.result.timingAnalysis?.length > 5" text @click="timingExpanded = !timingExpanded">{{ timingExpanded ? '收起' : `展开全部（${dailyReview.result.timingAnalysis.length}）` }}⌄</el-button></div><p v-if="!dailyReview.result.timingAnalysis?.length" class="empty">暂无成交分析</p><div v-for="group in visibleGroups(dailyReview.result.timingAnalysis, ['tradedAt'], timingExpanded, 5)" :key="group.symbol" class="symbol-group"><h4>{{ group.name }} <small>{{ group.symbol }} · {{ group.items.length }} 笔成交</small></h4><div v-for="(item, index) in group.items" :key="`${group.symbol}-${item.tradedAt}-${index}`" class="history-row"><span>{{ item.side === 'BUY' ? '买入' : '卖出' }}<small>{{ item.tradedAt }} · {{ item.price }}</small></span><b class="timing-metrics">金额 {{ item.amount }} 元<small>{{ item.accountPositionPct == null ? '成交占比数据不足' : `成交占总资产 ${item.accountPositionPct}%` }} · {{ item.snapshotPositionPct == null ? '快照仓位不足' : `快照个股仓位 ${item.snapshotPositionPct}%` }}</small></b><time>{{ reviewLabel(item.label) }} · {{ reviewLabel(item.positionLabel) }}<small>{{ item.rangePosition == null ? '缺少同日分钟行情' : `日内位置 ${item.rangePosition}` }} · {{ item.positionDataQuality === 'EXACT' ? '成交前快照' : item.positionDataQuality === 'ESTIMATED' ? '同日快照估算' : '仓位数据不足' }}</small></time></div></div></section>
          <section v-if="dailyReview.result.operationScore" class="history-card"><h3>评分构成</h3><div class="score-breakdown"><span>盈亏结果 {{ dailyReview.result.operationScore.profitability }}/30</span><span>T 执行 {{ dailyReview.result.operationScore.tExecution }}/30</span><span>买卖点 {{ dailyReview.result.operationScore.timing }}/25</span><span>计划纪律 {{ dailyReview.result.operationScore.discipline }}/15</span></div><p>{{ dailyReview.result.operationScore.explanation }}</p></section>
          <section class="history-card"><h3>发现与归因</h3><template v-for="item in dailyReview.result.findings" :key="item.category + item.message"><details v-if="item.details?.length" class="finding-item"><summary class="history-row"><span>{{ item.category }}<small>{{ item.factRefs.join(' · ') }}</small></span><b>{{ item.message }}</b><time>{{ item.level }}<small>查看 {{ item.details.length }} 条明细</small></time></summary><div class="finding-details"><div v-for="(detail, index) in item.details" :key="`${detail.symbol}-${detail.tradedAt || detail.buyTime}-${index}`"><b>{{ detail.name }} <small>{{ detail.symbol }}</small></b><span>{{ findingDetailText(detail) }}</span></div></div></details><div v-else class="history-row"><span>{{ item.category }}<small>{{ item.factRefs.join(' · ') }}</small></span><b>{{ item.message }}</b><time>{{ item.level }}<small>旧版结果，请重新生成复盘</small></time></div></template></section>
          <section class="history-card"><h3>下一步改进</h3><p v-for="action in dailyReview.result.actions" :key="action">• {{ action }}</p></section>
          <section class="notice"><b>可追溯信息</b><span>模型 {{ dailyReview.result.model }} · 提示版本 {{ dailyReview.result.promptVersion }} · 任务 {{ dailyReview.result.taskId || '旧版未记录' }}。{{ dailyReview.result.disclaimer }}</span></section>
        </template>
        <section class="history-card"><h3>历史复盘</h3><p v-if="!reviewHistory.length" class="empty">暂无复盘</p><div v-for="item in reviewHistory" :key="item.id" class="history-row" @click="loadDailyReview(item.reviewDate)"><span>{{ item.reviewDate }} 至 {{ item.reviewEndDate }}<small>{{ item.model }}</small></span><b>{{ item.promptVersion }}</b><time>{{ item.updatedAt }}</time></div></section>
      </template>

      <template v-else-if="activePanel === 'profile'">
        <section class="analysis-actions">
          <div><h2>近 90 日交易画像</h2><p>基于当前账号已记录成交生成，展示交易活跃度、计划纪律与主要交易标的</p></div>
          <el-button :loading="profileLoading" @click="loadTradingProfile">刷新画像</el-button>
        </section>
        <template v-if="tradingProfile">
          <section class="notice"><b>统计区间</b><span>{{ tradingProfile.windowStart }} 至 {{ tradingProfile.calculatedAt }}</span></section>
          <section class="metric-grid">
            <article><label>成交与活跃日</label><strong>{{ tradingProfile.overview.tradeCount }} 笔</strong><small>{{ tradingProfile.overview.activeDays }} 个活跃交易日 · {{ activityText(tradingProfile.activityLevel) }}</small></article>
            <article><label>平均单笔金额</label><strong>{{ tradingProfile.overview.averageTradeAmount }}</strong><small>买入 {{ tradingProfile.overview.buyCount }} 笔 · 卖出 {{ tradingProfile.overview.sellCount }} 笔</small></article>
            <article><label>计划内成交率</label><strong>{{ (Number(tradingProfile.discipline.plannedTradeRate) * 100).toFixed(1) }}%</strong><small>{{ disciplineText(tradingProfile.discipline.level) }}</small></article>
          </section>
          <section class="trade-stats"><article><small>买入成交金额</small><strong>{{ tradingProfile.overview.buyAmount }}</strong></article><article><small>卖出成交金额</small><strong>{{ tradingProfile.overview.sellAmount }}</strong></article><article><small>交易手续费</small><strong>{{ tradingProfile.overview.totalFee }}</strong></article><article><small>计划外成交</small><strong>{{ tradingProfile.discipline.unplannedTradeCount }} 笔</strong></article></section>
          <section class="history-card"><h3>主要交易标的（按成交额）</h3><p v-if="!tradingProfile.topSymbols.length" class="empty">近 90 日暂无成交记录</p><div v-for="item in tradingProfile.topSymbols" :key="item.symbol" class="history-row"><span>{{ item.name }}<small>{{ item.symbol }}</small></span><b>{{ item.tradeCount }} 笔成交</b><time>成交额 {{ item.turnover }}</time></div></section>
          <section class="notice"><b>说明</b><span>{{ tradingProfile.disclaimer }}</span></section>
        </template>
      </template>

      <template v-else-if="activePanel === 'strategy'">
        <section class="analysis-actions"><div><h2>策略与规则配置</h2><p>草稿可编辑，发布版本不可变；规则仅允许白名单结构化 DSL</p></div><el-button @click="newStrategy">新建策略</el-button></section>
        <section class="strategy-workspace">
          <aside class="history-card strategy-list"><h3>我的策略</h3><p v-if="!strategies.length" class="empty">暂无策略</p><button v-for="item in strategies" :key="item.id" :class="{ active: selectedStrategy?.id === item.id }" @click="selectStrategy(item)"><b>{{ item.name }}</b><small>{{ item.strategyKey }} · v{{ item.latestVersion }} · {{ item.status }}</small></button></aside>
          <article class="history-card strategy-editor"><el-input v-model="strategyName" placeholder="策略名称"/><el-input v-model="strategyJson" type="textarea" :rows="22" spellcheck="false"/><div class="strategy-actions"><el-button type="primary" :loading="strategySaving" @click="saveStrategy">保存草稿</el-button><el-button :disabled="!selectedStrategy" @click="validateStrategy">校验 DSL</el-button><el-button :disabled="!selectedStrategy || !selected" @click="simulateStrategy">模拟 {{ selected?.name }}</el-button><el-button type="success" :disabled="!selectedStrategy" @click="publishStrategy">发布新版本</el-button></div><el-alert v-if="strategyValidation" :type="strategyValidation.valid ? 'success' : 'error'" :title="strategyValidation.valid ? '配置校验通过' : `校验失败：${strategyValidation.errors.join('；')}`" :closable="false"/>
            <section v-if="strategySimulation" class="strategy-simulation-detail">
              <header><div><b>模拟结果：{{ strategySimulation.status }} · {{ permissionText(strategySimulation.permission) }}</b><span>评分 {{ strategySimulation.score ?? '—' }} · 评级 {{ strategySimulation.rating ?? '—' }} · 置信度 {{ strategySimulation.confidence == null ? '—' : `${Math.round(strategySimulation.confidence * 100)}%` }}</span></div><strong>{{ strategySimulation.positionLimitPct == null ? '未设置仓位上限' : `仓位上限 ${strategySimulation.positionLimitPct}%` }}</strong></header>
              <p class="simulation-conclusion">{{ simulationConclusion(strategySimulation) }}</p>
              <template v-if="strategySimulation.status === 'COMPLETED'">
                <div class="simulation-section"><h4>评分维度</h4><div class="simulation-dimensions"><article v-for="dimension in strategySimulation.dimensions" :key="dimension.id"><span>{{ strategyTerm(dimension.id) }}</span><b>{{ dimension.score }} 分</b><el-progress :percentage="dimension.score" :show-text="false"/><small>{{ dimension.components.map((item: any) => `${strategyTerm(item.indicator)} ${item.score}分`).join(' · ') }}</small></article></div></div>
                <div class="simulation-section"><h4>多周期考量</h4><div class="simulation-timeframes"><article v-for="item in strategySimulation.multiTimeframe" :key="item.timeframe"><b>{{ item.timeframe }}</b><span :class="item.trend.toLowerCase()">{{ trendText(item.trend) }}</span><small>强度 {{ (item.strength * 100).toFixed(2) }}%</small></article></div></div>
                <div class="simulation-section"><h4>规则与风险</h4><p v-if="!strategySimulation.riskAdjustments?.length" class="empty">没有规则产生风险修正；若结果仍为“观察”，表示没有规则明确授予计划许可。</p><div v-for="(action, index) in strategySimulation.riskAdjustments" :key="`${action.ruleId}-${index}`" class="simulation-rule"><b>{{ strategyRule(action.ruleId) }}</b><span>{{ actionText(action) }}</span></div><small class="rule-count">共评估 {{ strategySimulation.ruleExecutionTrace?.length || 0 }} 条规则，命中 {{ strategySimulation.ruleExecutionTrace?.filter((item: any) => item.matched).length || 0 }} 条。</small></div>
                <div class="simulation-section"><h4>数据质量</h4><div class="simulation-evidence"><span>综合质量 {{ Math.round(strategySimulation.dataQuality * 100) }}%</span><span v-for="item in strategySimulation.dataEvidence" :key="item.timeframe">{{ item.timeframe }}：{{ item.source }} · {{ item.fallbackUsed ? '已降级' : '主数据源' }} · {{ item.stale ? '数据过期' : '时效正常' }}</span></div></div>
                <details><summary>查看全部指标计算值（{{ strategySimulation.explanation?.length || 0 }} 项）</summary><div class="simulation-raw-list"><div v-for="item in strategySimulation.explanation" :key="item.id"><b>{{ strategyTerm(item.id) }}</b><span>{{ item.plugin }} · {{ item.timeframe }}</span><code>{{ item.value }}</code></div></div></details>
                <details><summary>查看规则逐条判断</summary><pre>{{ JSON.stringify(strategySimulation.ruleExecutionTrace, null, 2) }}</pre></details>
              </template>
              <small class="simulation-footnote">草稿模拟结果未写入正式分析历史，也不构成买卖建议。</small>
            </section>
          </article>
        </section>
        <section v-if="selectedStrategy" class="strategy-meta-grid">
          <article class="history-card"><h3>发布版本</h3><p v-if="!strategyVersions.length" class="empty">尚未发布版本</p><div v-for="version in strategyVersions" :key="version.id" class="strategy-version-row"><span><b>v{{ version.versionNo }}</b><small>{{ version.publishedAt }} · {{ version.configHash.slice(0, 12) }}</small></span><el-button size="small" @click="rollbackStrategy(version.versionNo)">回滚到此版本</el-button></div></article>
          <article class="history-card"><h3>版本差异</h3><div class="strategy-diff-select"><el-select v-model="strategyFromVersion" placeholder="起始版本"><el-option v-for="version in strategyVersions" :key="`from-${version.id}`" :label="`v${version.versionNo}`" :value="version.versionNo"/></el-select><span>→</span><el-select v-model="strategyToVersion" placeholder="目标版本"><el-option v-for="version in strategyVersions" :key="`to-${version.id}`" :label="`v${version.versionNo}`" :value="version.versionNo"/></el-select><el-button :disabled="strategyFromVersion == null || strategyToVersion == null" @click="compareStrategyVersions">比较</el-button></div><p v-if="!strategyDiff.length" class="empty">选择两个版本查看结构化字段变化</p><div v-for="change in strategyDiff" :key="change.path" class="strategy-change"><b>{{ change.path }}</b><small>{{ JSON.stringify(change.before) }} → {{ JSON.stringify(change.after) }}</small></div></article>
          <article class="history-card strategy-audit"><h3>审计日志</h3><p v-if="!strategyAudit.length" class="empty">暂无审计记录</p><div v-for="entry in strategyAudit" :key="entry.id"><b>{{ entry.action }}</b><span>{{ entry.createdAt }}</span><small>{{ JSON.stringify(entry.detailsJson) }}</small></div></article>
        </section>
        <section class="notice"><b>安全边界</b><span>禁止执行 Python、JavaScript、SQL 或动态表达式；已发布配置以内容哈希固定，后续修改将创建新版本。</span></section>
      </template>

      <template v-else>
        <section class="analysis-actions"><div><h2>用户管理</h2><p>新增账号、调整角色、控制状态及重置密码</p></div></section>
        <section class="history-card user-create-card">
          <h3>新增用户</h3>
          <div class="user-create-form">
            <el-input v-model="createUserForm.username" maxlength="64" placeholder="用户名（字母、数字、点、横线或下划线）"/>
            <el-input v-model="createUserForm.password" type="password" show-password maxlength="72" placeholder="初始密码（至少 8 位）"/>
            <el-checkbox v-model="createUserForm.admin">授予管理员权限</el-checkbox>
            <el-button type="primary" :loading="userCreating" @click="createUser">创建用户</el-button>
          </div>
        </section>
        <section class="history-card">
          <h3>用户列表</h3>
          <el-table :data="managedUsers" class="user-table">
            <el-table-column prop="username" label="用户名" min-width="150"><template #default="scope"><b>{{ scope.row.username }}</b><small v-if="scope.row.currentUser"> 当前账号</small></template></el-table-column>
            <el-table-column prop="status" label="状态" width="110"><template #default="scope"><el-tag :type="scope.row.status === 'ACTIVE' ? 'success' : 'info'">{{ scope.row.status === 'ACTIVE' ? '启用' : '停用' }}</el-tag></template></el-table-column>
            <el-table-column label="管理员" width="120"><template #default="scope"><el-switch :model-value="scope.row.roles.includes('ADMIN')" :disabled="scope.row.currentUser" @change="updateUserAdmin(scope.row, $event)"/></template></el-table-column>
            <el-table-column prop="createdAt" label="创建时间" min-width="180"/>
            <el-table-column label="操作" width="220"><template #default="scope"><el-button size="small" @click="resetUserPassword(scope.row)">重置密码</el-button><el-button size="small" :type="scope.row.status === 'ACTIVE' ? 'danger' : 'success'" :disabled="scope.row.currentUser" @click="updateUserStatus(scope.row)">{{ scope.row.status === 'ACTIVE' ? '停用' : '启用' }}</el-button></template></el-table-column>
          </el-table>
        </section>
        <section class="notice"><b>权限说明</b><span>普通用户可使用交易、复盘、策略和自选功能；管理员额外拥有用户管理和全量证券同步权限。</span></section>
      </template>
    </main>
    <el-dialog v-model="watchlistDialogVisible" title="添加自选股票" width="520px">
      <div class="stock-sync-bar">
        <span>主数据：{{ stockSyncStatus?.status === 'SUCCESS' ? `${stockSyncStatus.fetchedCount} 只` : '尚未同步' }}</span>
        <el-button v-if="isAdmin" size="small" :loading="stockSyncing" @click="syncStockMaster">同步全量 A 股</el-button>
      </div>
      <el-select v-model="watchlistSearchId" filterable remote reserve-keyword :remote-method="searchWatchlistStocks" placeholder="输入证券代码或名称" style="width:100%">
        <el-option v-for="stock in watchlistOptions" :key="stock.id" :label="`${stock.name}（${stock.symbol}）`" :value="stock.id"/>
      </el-select>
      <div class="watchlist-search-results">
        <div v-for="stock in watchlistOptions" :key="stock.id" class="watchlist-search-row">
          <span><b>{{ stock.name }}</b><small>{{ stock.symbol }} · {{ stock.market }}</small></span>
          <el-button v-if="!isWatched(stock.id)" size="small" type="primary" @click="addToWatchlist(stock)">加入自选</el-button>
          <el-button v-else size="small" disabled>已添加</el-button>
        </div>
      </div>
    </el-dialog>
  </div>
</template>
