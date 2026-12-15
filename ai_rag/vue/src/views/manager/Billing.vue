<template>
  <div class="billing-page">
    <!-- 顶部：口径与当前时段。财务数据最怕"不知道按什么价算的" -->
    <div class="head-line">
      <div>
        <div class="page-title">计费中心</div>
        <div class="page-sub">RAG 项目全链路成本：编译、问答、引用知识库，按 DeepSeek 官网价目折算</div>
      </div>
      <div class="head-tags">
        <el-tag :type="data.summary.peak ? 'danger' : 'success'" effect="dark" size="large">
          {{ data.summary.peak ? '高峰时段 ×2' : '闲时计价 ×1' }}
        </el-tag>
        <span class="gen-at">数据截至 {{ data.summary.generated_at || '-' }}</span>
      </div>
    </div>

    <!-- KPI：六个数就是一张财务损益表的最小集 -->
    <div class="kpi-grid">
      <div class="kpi" v-for="k in kpis" :key="k.label">
        <div class="kpi-label">{{ k.label }}</div>
        <div class="kpi-value">{{ k.value }}</div>
        <div class="kpi-note">{{ k.note }}</div>
      </div>
    </div>

    <div class="grid-2">
      <!-- 趋势：编译与问答分开堆叠，能看出钱是"一次性投入"还是"持续消耗" -->
      <div class="card block">
        <div class="block-head">
          <span class="block-title">近 14 天支出趋势</span>
          <el-radio-group v-model="data.days" size="small" @change="loadTrend">
            <el-radio-button :value="7">7 天</el-radio-button>
            <el-radio-button :value="14">14 天</el-radio-button>
            <el-radio-button :value="30">30 天</el-radio-button>
          </el-radio-group>
        </div>
        <div ref="trendRef" class="trend-chart"></div>
      </div>

      <!-- 当前模型 + 价目：谁在花钱、单价多少，一眼对上 -->
      <div class="card block">
        <div class="block-head">
          <span class="block-title">当前模型与价目</span>
          <span class="unit">元 / 百万 tokens</span>
        </div>
        <div class="model-row">
          <div class="model-item">
            <span class="model-label">对话</span>
            <span class="model-name" :class="{ warn: !data.summary.models.chat.priced }">
              {{ data.summary.models.chat.name }}
            </span>
          </div>
          <div class="model-item">
            <span class="model-label">向量</span>
            <span class="model-name">{{ data.summary.models.embedding.name }}</span>
          </div>
          <div class="model-item">
            <span class="model-label">重排</span>
            <span class="model-name">{{ data.summary.models.rerank.name }}</span>
          </div>
        </div>
        <el-alert
            v-if="!data.summary.models.chat.priced"
            type="warning"
            :closable="false"
            show-icon
            class="priced-tip"
            :title="`当前模型未公开定价，按 ${data.summary.priced_as} 档估算，仅用于横向对比`"
        />
        <el-table :data="data.summary.price_table" size="small" class="price-table">
          <el-table-column prop="model" label="模型" min-width="120">
            <template #default="scope">
              <span :class="{ 'price-current': scope.row.current }">{{ scope.row.model }}</span>
              <el-tag v-if="scope.row.current" size="small" type="info" class="cur-tag">估算档</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="tier" label="档位" width="82" />
          <el-table-column prop="hit" label="命中缓存" width="86" align="right" />
          <el-table-column prop="miss" label="未命中" width="74" align="right" />
          <el-table-column prop="out" label="输出" width="66" align="right" />
        </el-table>
      </div>
    </div>

    <!-- 知识库成本明细：本页的核心，回答"每个库到底花了多少" -->
    <div class="card block">
      <div class="block-head">
        <span class="block-title">知识库成本明细</span>
        <span class="unit">编译 = 页面成稿一次性投入；问答 = 该库的持续调用成本</span>
      </div>
      <el-table
          :data="data.byKb"
          stripe
          show-summary
          :summary-method="kbSummary"
          class="kb-table"
      >
        <el-table-column prop="kb_name" label="知识库" min-width="170" show-overflow-tooltip />
        <el-table-column prop="pages" label="Wiki 页" width="82" align="right" />
        <el-table-column prop="sections" label="小节" width="70" align="right" />
        <el-table-column label="编译 tokens" width="118" align="right">
          <template #default="scope">{{ num(scope.row.build_tokens) }}</template>
        </el-table-column>
        <el-table-column label="编译成本" width="104" align="right">
          <template #default="scope">{{ money(scope.row.build_cost) }}</template>
        </el-table-column>
        <el-table-column prop="ask_runs" label="问答次数" width="90" align="right" />
        <el-table-column label="问答成本" width="104" align="right">
          <template #default="scope">{{ money(scope.row.ask_cost) }}</template>
        </el-table-column>
        <el-table-column label="引用库成本(参考)" width="140" align="right">
          <template #default="scope"><span class="muted">{{ money(scope.row.cited_cost) }}</span></template>
        </el-table-column>
        <el-table-column label="合计" width="110" align="right">
          <template #default="scope"><b class="total-cell">{{ money(scope.row.total_cost) }}</b></template>
        </el-table-column>
        <el-table-column label="占比" min-width="130">
          <template #default="scope">
            <div class="share">
              <el-progress :percentage="Math.round((scope.row.share || 0) * 100)" :stroke-width="8" :show-text="false" />
              <span>{{ ((scope.row.share || 0) * 100).toFixed(1) }}%</span>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 总账流水：编译与问答混排，按时间倒序，能查到每一笔 -->
    <div class="card block">
      <div class="block-head">
        <span class="block-title">费用流水</span>
        <span class="unit">共 {{ data.ledger.total }} 笔 · 小计 {{ money(data.ledger.sum_cost) }}</span>
      </div>
      <div class="filters">
        <el-select v-model="data.kind" style="width: 130px" placeholder="全部类型">
          <el-option label="全部类型" value="" />
          <el-option label="编译" value="编译" />
          <el-option label="问答" value="问答" />
        </el-select>
        <el-select v-model="data.kbId" style="width: 190px" placeholder="全部知识库">
          <el-option label="全部知识库" value="" />
          <el-option v-for="kb in data.byKb" :key="kb.kb_id" :label="kb.kb_name" :value="String(kb.kb_id)" />
        </el-select>
        <el-button type="primary" plain @click="loadLedger(1)">查询</el-button>
      </div>
      <el-table :data="data.ledger.list" stripe size="small">
        <el-table-column prop="time" label="时间" width="160" />
        <el-table-column prop="kind" label="类型" width="72">
          <template #default="scope">
            <el-tag :type="scope.row.kind === '编译' ? 'warning' : 'success'" size="small">
              {{ scope.row.kind }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="kb_name" label="知识库" width="150" show-overflow-tooltip />
        <el-table-column prop="item" label="条目" min-width="240" show-overflow-tooltip />
        <el-table-column prop="detail" label="说明" min-width="180" show-overflow-tooltip />
        <el-table-column label="输入/输出" width="100" align="right">
          <template #default="scope">{{ num(scope.row.prompt_tokens) }}/{{ num(scope.row.completion_tokens) }}</template>
        </el-table-column>
        <el-table-column label="金额" width="100" align="right">
          <template #default="scope">{{ money(scope.row.cost) }}</template>
        </el-table-column>
        <el-table-column prop="source" label="口径" width="70" />
      </el-table>
      <el-pagination
          background
          layout="prev, pager, next, sizes, total"
          :total="data.ledger.total"
          :page-size="data.pageSize"
          :current-page="data.pageNum"
          :page-sizes="[10, 20, 50]"
          style="margin-top: 12px; justify-content: flex-end"
          @current-change="loadLedger"
          @size-change="onSizeChange"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import * as echarts from 'echarts'
import request from '@/utils/request'

const data = reactive({
  summary: {
    peak: false,
    generated_at: '',
    priced_as: 'deepseek-flash',
    models: { chat: {}, embedding: {}, rerank: {} },
    price_table: [],
    kpi: {},
  },
  byKb: [],
  trend: [],
  days: 14,
  ledger: { total: 0, list: [], sum_cost: 0 },
  kind: '',
  kbId: '',
  pageNum: 1,
  pageSize: 10,
})

const trendRef = ref(null)
let chart = null

const kpis = computed(() => {
  const k = data.summary.kpi || {}
  return [
    { label: '累计总支出', value: money(k.total_cost), note: `编译 ${money(k.build_cost)} + 问答 ${money(k.ask_cost)}` },
    { label: '本月支出', value: money(k.month_cost), note: '自然月，含编译与问答' },
    { label: '今日支出', value: money(k.today_cost), note: '按北京时间切日' },
    { label: '平均每次问答', value: money(k.avg_ask_cost), note: `${k.ask_runs || 0} 次问答` },
    { label: '缓存命中率', value: ((k.cache_hit_rate || 0) * 100).toFixed(1) + '%', note: `命中 ${num(k.cached_tokens)} / 输入 ${num(k.prompt_tokens)} tokens` },
    { label: 'Wiki 编译', value: `${k.page_count || 0} 页`, note: `${num((k.build_prompt_tokens || 0) + (k.build_completion_tokens || 0))} tokens` },
  ]
})

function money(v) {
  const n = Number(v || 0)
  if (!n) return '¥0.00'
  if (n < 0.01) return '¥' + n.toFixed(6)
  if (n < 1) return '¥' + n.toFixed(4)
  return '¥' + n.toFixed(2)
}

function num(v) {
  return Number(v || 0).toLocaleString('zh-CN')
}

function kbSummary({ columns, data: rows }) {
  return columns.map((col, index) => {
    if (index === 0) return '合计'
    if (['build_tokens', 'pages', 'sections', 'ask_runs'].includes(col.property)) {
      return num(rows.reduce((s, r) => s + Number(r[col.property] || 0), 0))
    }
    if (col.label === '编译成本') return money(rows.reduce((s, r) => s + r.build_cost, 0))
    if (col.label === '问答成本') return money(rows.reduce((s, r) => s + r.ask_cost, 0))
    if (col.label === '引用库成本(参考)') return money(rows.reduce((s, r) => s + r.cited_cost, 0))
    if (col.label === '合计') return money(rows.reduce((s, r) => s + r.total_cost, 0))
    return ''
  })
}

function renderTrend() {
  if (!trendRef.value) return
  if (!chart) chart = echarts.init(trendRef.value)
  const labels = data.trend.map((d) => d.label)
  chart.setOption(
    {
      tooltip: {
        trigger: 'axis',
        valueFormatter: (v) => '¥' + Number(v).toFixed(6),
      },
      legend: { data: ['编译', '问答'], right: 10, top: 4 },
      grid: { left: 52, right: 16, top: 40, bottom: 28 },
      xAxis: { type: 'category', data: labels, axisLine: { lineStyle: { color: '#d7dbe7' } }, axisLabel: { color: '#7b849b' } },
      yAxis: {
        type: 'value',
        name: '元',
        nameTextStyle: { color: '#7b849b' },
        splitLine: { lineStyle: { color: '#eef1f7' } },
        axisLabel: { color: '#7b849b', formatter: (v) => (v < 0.01 ? v.toFixed(4) : v) },
      },
      series: [
        {
          name: '编译',
          type: 'bar',
          stack: 'cost',
          barMaxWidth: 26,
          itemStyle: { color: '#7c6cf0', borderRadius: [0, 0, 0, 0] },
          data: data.trend.map((d) => d.build_cost),
        },
        {
          name: '问答',
          type: 'bar',
          stack: 'cost',
          barMaxWidth: 26,
          itemStyle: { color: '#22a06b', borderRadius: [4, 4, 0, 0] },
          data: data.trend.map((d) => d.ask_cost),
        },
      ],
    },
    true
  )
}

async function loadSummary() {
  const res = await request.get('/billing/summary')
  data.summary = res.data
}

async function loadByKb() {
  const res = await request.get('/billing/by-kb')
  data.byKb = res.data
}

async function loadTrend() {
  const res = await request.get('/billing/trend', { params: { days: data.days } })
  data.trend = res.data
  renderTrend()
}

async function loadLedger(page = data.pageNum) {
  data.pageNum = page
  const res = await request.get('/billing/ledger', {
    params: { page_num: page, page_size: data.pageSize, kind: data.kind, kb_id: data.kbId },
  })
  data.ledger = res.data
}

function onSizeChange(size) {
  data.pageSize = size
  loadLedger(1)
}

function onResize() {
  chart && chart.resize()
}

onMounted(async () => {
  await Promise.all([loadSummary(), loadByKb(), loadTrend(), loadLedger(1)])
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart && chart.dispose()
})
</script>

<style scoped>
.billing-page {
  padding: 2px 2px 16px;
}

.head-line {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  margin: 4px 0 14px;
}

.page-title {
  font-size: 22px;
  font-weight: 700;
  color: #1f2430;
  letter-spacing: 0.5px;
}

.page-sub {
  margin-top: 4px;
  font-size: 13px;
  color: #7b849b;
}

.head-tags {
  display: flex;
  align-items: center;
  gap: 12px;
}

.gen-at {
  font-size: 12px;
  color: #9aa1b4;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}

.kpi {
  background: linear-gradient(180deg, #ffffff 0%, #fbfcff 100%);
  border: 1px solid #e8ebf3;
  border-radius: 10px;
  padding: 14px 16px;
  box-shadow: 0 2px 8px rgba(31, 36, 48, 0.04);
}

.kpi-label {
  font-size: 12px;
  color: #7b849b;
}

.kpi-value {
  margin: 6px 0 4px;
  font-size: 21px;
  font-weight: 700;
  color: #1f2430;
  font-variant-numeric: tabular-nums;
}

.kpi-note {
  font-size: 11px;
  color: #9aa1b4;
  line-height: 1.5;
}

.grid-2 {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
  gap: 12px;
}

.block {
  margin-bottom: 12px;
  padding: 14px 16px 16px;
}

.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.block-title {
  font-size: 15px;
  font-weight: 600;
  color: #1f2430;
}

.unit {
  font-size: 12px;
  color: #9aa1b4;
}

.trend-chart {
  width: 100%;
  height: 260px;
}

.model-row {
  display: flex;
  gap: 10px;
  margin-bottom: 10px;
}

.model-item {
  flex: 1;
  min-width: 0;
  background: #f7f8fc;
  border: 1px solid #eceff6;
  border-radius: 8px;
  padding: 8px 10px;
}

.model-label {
  display: block;
  font-size: 11px;
  color: #9aa1b4;
}

.model-name {
  display: block;
  margin-top: 2px;
  font-size: 13px;
  font-weight: 600;
  color: #2a3040;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-name.warn {
  color: #c17d1a;
}

.priced-tip {
  margin-bottom: 8px;
}

.price-table :deep(.el-table__cell) {
  padding: 5px 0;
}

.price-current {
  font-weight: 700;
  color: #5b4bd6;
}

.cur-tag {
  margin-left: 6px;
  transform: scale(0.9);
}

.kb-table :deep(.el-table__footer) {
  font-weight: 700;
}

.total-cell {
  color: #1f2430;
}

.muted {
  color: #9aa1b4;
}

.share {
  display: flex;
  align-items: center;
  gap: 8px;
}

.share :deep(.el-progress) {
  flex: 1;
  min-width: 60px;
}

.share span {
  width: 44px;
  text-align: right;
  font-size: 12px;
  color: #7b849b;
}

.filters {
  display: flex;
  gap: 10px;
  margin-bottom: 10px;
}

@media (max-width: 1360px) {
  .kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .grid-2 {
    grid-template-columns: 1fr;
  }
}
</style>
