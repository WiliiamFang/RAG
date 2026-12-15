<template>
  <div>
    <div class="card" style="margin-bottom: 5px">
      <!-- 排查入口：先按状态筛（无命中/失败最常看），再按空间收窄 -->
      <el-select v-model="data.status" clearable style="width: 140px; margin-right: 10px" placeholder="运行状态">
        <el-option label="已完成" value="已完成" />
        <el-option label="无命中" value="无命中" />
        <el-option label="失败" value="失败" />
        <el-option label="已停止" value="已停止" />
      </el-select>
      <el-select v-model="data.spaceId" clearable style="width: 180px; margin-right: 10px" placeholder="知识空间">
        <el-option v-for="s in data.spaces" :key="s.id" :label="s.kb_name || s.name" :value="s.id" />
      </el-select>
      <el-input
          v-model="data.keyword"
          clearable
          style="width: 260px; margin-right: 10px"
          placeholder="按问题关键字搜"
          @keyup.enter="load"
      />
      <el-button type="info" plain @click="load">查询</el-button>
      <el-button type="warning" plain style="margin: 0 10px" @click="reset">重置</el-button>
      <el-button type="primary" plain @click="goAsk">去问答</el-button>
    </div>

    <div class="card" style="margin-bottom: 5px">
      <el-table stripe :data="data.tableData" @row-click="viewTimeline">
        <el-table-column prop="id" label="运行ID" width="80" />
        <el-table-column prop="question" label="问题" min-width="260" show-overflow-tooltip />
        <el-table-column prop="space_name" label="空间" width="140" show-overflow-tooltip />
        <el-table-column prop="status" label="状态" width="90">
          <template #default="scope">
            <el-tag :type="statusColor(scope.row.status)" size="small">{{ scope.row.status }}</el-tag>
          </template>
        </el-table-column>
        <!-- 这三个数就是这条链路的形状：引用几节、召回几片、资料多少字 -->
        <el-table-column prop="sections_count" label="引用" width="70" />
        <el-table-column prop="chunks" label="片段" width="70" />
        <el-table-column prop="context_chars" label="资料字数" width="90" />
        <el-table-column prop="first_token_millis" label="首字(ms)" width="90" />
        <el-table-column prop="cost_millis" label="耗时(ms)" width="95" />
        <!-- 本次调用 + 当时写入知识库的价格，两笔钱分开列 -->
        <el-table-column label="调用+知识库" width="150">
          <template #default="scope">
            <span class="mono">¥{{ money(scope.row.cost) }} + ¥{{ money(scope.row.kb_cost) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="create_time" label="时间" width="170" />
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="scope">
            <el-button type="primary" size="small" @click.stop="viewTimeline(scope.row)">链路</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
    <div class="card" v-if="data.total">
      <el-pagination
          v-model:current-page="data.pageNum"
          background
          layout="total, prev, pager, next"
          :page-size="data.pageSize"
          :total="data.total"
          @current-change="load"
      />
    </div>

    <el-drawer v-model="data.visible" title="Wiki 问答链路" size="60%" destroy-on-close>
      <template v-if="data.detail.run">
        <div class="run-head">
          <el-tag :type="statusColor(data.detail.run.status)">{{ data.detail.run.status }}</el-tag>
          <span class="run-no">{{ data.detail.run.run_no }}</span>
          <span class="muted">{{ data.detail.run.create_time }}</span>
        </div>
        <p class="question">{{ data.detail.run.question }}</p>
        <div class="metrics">
          <span>空间：{{ data.detail.run.space_name || '全部空间' }}</span>
          <span>引用 {{ data.detail.run.sections_count }} 节</span>
          <span>召回 {{ data.detail.run.chunks }} 片段</span>
          <span>资料 {{ data.detail.run.context_chars }} 字</span>
          <span>首字 {{ data.detail.run.first_token_millis || '-' }} ms</span>
          <span>总耗时 {{ data.detail.run.cost_millis || '-' }} ms</span>
        </div>
        <!-- 成本拆成三笔：本次生成、被引用页面的写入成本、合计 -->
        <div class="cost">
          <span>输入 <b>{{ data.detail.run.prompt_tokens || 0 }}</b> tokens（缓存命中 {{ data.detail.run.cached_tokens || 0 }}）</span>
          <span>输出 <b>{{ data.detail.run.completion_tokens || 0 }}</b> tokens</span>
          <span>本次调用 <b>¥{{ money(data.detail.run.cost) }}</b></span>
          <span>知识库写入 <b>¥{{ money(data.detail.run.kb_cost) }}</b></span>
          <span>合计 <b>¥{{ money(totalCost(data.detail.run)) }}</b></span>
          <span class="muted">按 DeepSeek 官网价估算 · {{ data.detail.run.model_name || '-' }}</span>
        </div>
        <el-alert v-if="data.detail.run.error_message" :title="data.detail.run.error_message" type="error" :closable="false" style="margin-bottom: 10px" />

        <el-tabs>
          <el-tab-pane :label="`链路步骤 (${data.detail.steps.length})`">
            <!-- 链路记录上线前的历史运行没有步骤，给一句明确的话，别让抽屉看起来像坏了 -->
            <el-empty
                v-if="!data.detail.steps.length"
                description="这次运行没有记录到步骤（可能早于链路记录上线）"
                :image-size="70"
            />
            <el-timeline v-else style="max-height: 52vh; overflow: auto; padding-left: 4px">
              <el-timeline-item
                  v-for="step in data.detail.steps"
                  :key="step.id"
                  :type="nodeColor(step.node_name)"
                  :timestamp="`第 ${step.step_index} 步 · ${step.node_name} · ${step.cost_millis || 0}ms`"
              >
                <div class="step-name">
                  {{ step.step_name }}
                  <el-tag v-if="step.step_status !== '成功'" type="danger" size="small">{{ step.step_status }}</el-tag>
                </div>
                <!-- 只有 generate 这类真调模型的步骤才有 token，其余步骤不显示这行 -->
                <div v-if="step.prompt_tokens || step.completion_tokens" class="step-cost">
                  tokens {{ step.prompt_tokens || 0 }} / {{ step.completion_tokens || 0 }} · ¥{{ money(step.cost) }}
                </div>
                <details v-if="step.request_params" class="io">
                  <summary>入参</summary>
                  <pre>{{ pretty(step.request_params) }}</pre>
                </details>
                <details v-if="step.response_result" class="io">
                  <summary>返回</summary>
                  <pre>{{ pretty(step.response_result) }}</pre>
                </details>
                <p v-if="step.error_message" class="err">{{ step.error_message }}</p>
              </el-timeline-item>
            </el-timeline>
          </el-tab-pane>

          <el-tab-pane :label="`引用 (${data.detail.citations.length})`">
            <el-table :data="data.detail.citations" size="small">
              <el-table-column prop="no" label="#" width="50" />
              <el-table-column prop="page_title" label="页面" min-width="160" show-overflow-tooltip />
              <el-table-column prop="heading" label="小节" min-width="160" show-overflow-tooltip />
              <el-table-column prop="score" label="分数" width="80" />
              <el-table-column label="" width="90">
                <template #default="scope">
                  <el-button link type="primary" @click="openWiki(scope.row)">原文</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane label="答案回放">
            <pre class="answer">{{ data.detail.run.answer || '（无答案）' }}</pre>
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { onMounted, reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'
import request from '@/utils/request.js'

const router = useRouter()
const data = reactive({
  tableData: [],
  pageNum: 1,
  pageSize: 10,
  total: 0,
  status: '',
  spaceId: '',
  keyword: '',
  spaces: [],
  visible: false,
  detail: { run: null, citations: [], steps: [] }
})

const load = () => {
  request.get('/wiki/runs', {
    params: {
      page_num: data.pageNum,
      page_size: data.pageSize,
      status: data.status,
      space_id: data.spaceId || '',
      keyword: data.keyword
    }
  }).then(res => {
    if (res.code === '200') {
      data.tableData = res.data?.list || []
      data.total = res.data?.total || 0
    } else {
      ElMessage.error(res.msg)
    }
  })
}

const loadSpaces = () => {
  request.get('/wiki/space/list').then(res => {
    if (res.code === '200') {
      data.spaces = res.data || []
    }
  })
}

const viewTimeline = (row) => {
  const runId = typeof row === 'object' ? row.id : row
  request.get('/wiki/steps/' + runId).then(res => {
    if (res.code === '200') {
      data.detail = { run: res.data.run, citations: res.data.citations || [], steps: res.data.steps || [] }
      data.visible = true
    } else {
      ElMessage.error(res.msg)
    }
  })
}

const openWiki = (citation) => {
  router.push({ path: '/manager/wiki', query: { page: citation.page_id, sec: citation.section_id } })
}

const goAsk = () => {
  router.push('/manager/wikiAsk')
}

const reset = () => {
  data.status = ''
  data.spaceId = ''
  data.keyword = ''
  data.pageNum = 1
  load()
}

const statusColor = (status) => {
  if (status === '已完成') return 'success'
  if (status === '无命中') return 'warning'
  if (status === '失败') return 'danger'
  return 'info'
}

const nodeColor = (node) => {
  if (node === 'retrieve') return 'success'
  if (node === 'select' || node === 'context') return 'primary'
  if (node === 'generate') return 'warning'
  if (node === 'fallback') return 'danger'
  return 'primary'
}

const pretty = (text) => {
  try {
    return JSON.stringify(JSON.parse(text), null, 2)
  } catch (e) {
    return text
  }
}

// 金额都很小，保留 6 位再截掉末尾 0
const money = (value) => {
  const n = Number(value || 0)
  if (!n) return '0'
  return n.toFixed(6).replace(/0+$/, '').replace(/\.$/, '')
}

// 本次调用 + 知识库写入，就是这条问答的总价
const totalCost = (run) => Number(run?.cost || 0) + Number(run?.kb_cost || 0)

onMounted(() => {
  loadSpaces()
  // 从问答页“查看链路”跳过来时带 run=<id>，直接打开那次运行
  const runId = router.currentRoute.value.query.run
  load()
  if (runId) {
    viewTimeline(Number(runId))
  }
})
</script>

<style scoped>
.run-head { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
.run-no { font-family: Consolas, monospace; color: #606266; }
.muted { color: #909399; font-size: 12px; }
.question { font-size: 16px; font-weight: 600; margin: 0 0 10px; color: #303133; }
.metrics { display: flex; flex-wrap: wrap; gap: 8px 18px; color: #606266; font-size: 13px; padding: 10px 12px; background: #f7f8fa; border-radius: 6px; margin-bottom: 12px; }
.cost { display: flex; flex-wrap: wrap; gap: 8px 16px; color: #303133; font-size: 13px; padding: 10px 12px; background: #f0f7ff; border: 1px solid #d9ecff; border-radius: 6px; margin-bottom: 12px; }
.cost b { color: #1f6feb; }
.step-cost { font-size: 12px; color: #409eff; margin: 2px 0 4px; }
.mono { font-family: Consolas, monospace; }
.step-name { font-weight: 600; margin-bottom: 6px; display: flex; gap: 8px; align-items: center; }
.io { margin: 4px 0; }
.io summary { cursor: pointer; color: #409eff; font-size: 12px; }
.io pre { background: #f7f8fa; border: 1px solid #ebeef5; border-radius: 4px; padding: 8px; font-size: 12px; max-height: 220px; overflow: auto; white-space: pre-wrap; word-break: break-all; margin: 4px 0 0; }
.err { color: #f56c6c; font-size: 12px; }
.answer { white-space: pre-wrap; background: #f7f8fa; border-radius: 6px; padding: 12px; font-size: 13px; line-height: 1.8; max-height: 60vh; overflow: auto; }
</style>
