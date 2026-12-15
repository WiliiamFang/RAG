<template>
  <div class="wiki-ask">
    <!-- 提问区：空间可以限定，默认在所有空间里找 -->
    <div class="card ask-card">
      <div class="ask-title">
        Wiki 问答
        <span class="ask-sub">只用 Wiki 小节回答，答案带可点击的小节引用</span>
      </div>

      <div class="ask-row">
        <el-select v-model="spaceId" class="space-select" placeholder="全部空间">
          <el-option label="全部空间" :value="0" />
          <el-option v-for="s in spaces" :key="s.id" :label="s.name" :value="s.id" />
        </el-select>
        <el-input
            v-model="question"
            class="ask-input"
            type="textarea"
            :rows="2"
            resize="none"
            placeholder="问一个知识库里应该有答案的问题，例如：设备故障怎么申请售后？"
            @keydown.enter.exact.prevent="ask"
        />
        <el-button type="primary" :loading="loading" class="ask-btn" @click="ask">提问</el-button>
      </div>

      <div class="examples">
        <span class="examples-label">试试：</span>
        <el-tag
            v-for="item in examples"
            :key="item"
            class="example-tag"
            effect="plain"
            @click="useExample(item)"
        >{{ item }}</el-tag>
      </div>
    </div>

    <!-- 空状态：还没问过 -->
    <div v-if="!asked" class="card empty-card">
      <div class="empty-title">它和「问答测试」的区别</div>
      <p>
        问答测试走的是片段检索：召回的是原始片段，答案按片段编号引用。
        这里走的是 Wiki 小节：先检索片段定位到「问题落在哪些主题」，再让模型只依据这些小节的成稿回答，
        所以引用能精确到《页面》· 小节，点一下就能回到 Wiki 原文。
      </p>
    </div>

    <!-- 回答区 -->
    <div v-else class="card answer-card">
      <div class="answer-meta">
        <span v-if="citations.length">
          引用 <b>{{ citations.length }}</b> 个小节 · 命中 <b>{{ chunks }}</b> 条片段
        </span>
        <span v-else class="meta-warn">没有命中任何小节</span>
        <span v-if="costMillis !== null" class="meta-cost">耗时 {{ costMillis }} ms</span>
      </div>

      <!-- 引用在小节正文之前出现：模型还在生成时，来源已经可以先看 -->
      <div v-if="citations.length" class="cite-list">
        <div
            v-for="item in citations"
            :key="item.section_id"
            class="cite-item"
            @click="goSection(item)"
        >
          <span class="cite-no">{{ item.no }}</span>
          <span class="cite-text">
            <b>{{ item.page_title }}</b>
            <span class="cite-heading">· {{ item.heading }}</span>
          </span>
          <span class="cite-score">{{ item.score }}</span>
        </div>
      </div>

      <div class="answer-body">
        <MarkdownText :content="answer" />
        <span v-if="loading" class="typing">▍</span>
      </div>

      <el-alert
          v-if="error"
          class="answer-error"
          type="error"
          :title="error"
          :closable="false"
          show-icon
      />
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import MarkdownText from '@/components/MarkdownText.vue'
import { streamPost } from '@/utils/sse.js'
import request from '@/utils/request.js'

const router = useRouter()

const spaces = ref([])
// 0 表示不限定空间，请求里转成 null，后端就查所有空间的片段
const spaceId = ref(0)
const question = ref('')
const asked = ref(false)
const loading = ref(false)
const answer = ref('')
const citations = ref([])
const chunks = ref(0)
const costMillis = ref(null)
const error = ref('')

const examples = [
  '设备出现故障怎么申请售后维修？',
  '出差住宿和交通的报销标准是多少？',
  'GTE-3000 怎么升级固件？'
]

const loadSpaces = () => {
  request.get('/wiki/space/list').then(res => {
    spaces.value = res.data || []
  })
}

const useExample = (text) => {
  question.value = text
  ask()
}

const ask = () => {
  const q = question.value.trim()
  if (!q) {
    ElMessage.warning('请输入问题')
    return
  }
  if (loading.value) return

  asked.value = true
  loading.value = true
  answer.value = ''
  citations.value = []
  chunks.value = 0
  costMillis.value = null
  error.value = ''

  streamPost(
      '/wiki/ask',
      { question: q, space_id: spaceId.value || null },
      (event, data) => {
        if (event === 'citations') {
          citations.value = data.sections || []
          chunks.value = data.chunks || 0
        } else if (event === 'delta') {
          answer.value += data.text || ''
        } else if (event === 'done') {
          costMillis.value = data.cost_millis ?? null
          chunks.value = data.chunks ?? chunks.value
          loading.value = false
        } else if (event === 'error') {
          error.value = data.message || '回答失败'
          loading.value = false
        }
      }
  ).catch(exc => {
    error.value = '请求失败：' + (exc?.message || exc)
    loading.value = false
  })
}

// 跳到 Wiki 页面并定位到该小节；WikiPage 里读 query 里的 page / sec
const goSection = (item) => {
  router.push({ path: '/manager/wiki', query: { page: item.page_id, sec: item.section_id } })
}

loadSpaces()
</script>

<style scoped>
.wiki-ask {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.ask-card {
  padding: 18px 20px 14px;
}

.ask-title {
  font-size: 17px;
  font-weight: 600;
  color: #1f2937;
  margin-bottom: 14px;
}

.ask-sub {
  margin-left: 10px;
  font-size: 12px;
  font-weight: 400;
  color: #98a2b3;
}

.ask-row {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.space-select {
  width: 190px;
  flex-shrink: 0;
}

.ask-input {
  flex: 1;
}

.ask-btn {
  height: 54px;
  width: 84px;
}

.examples {
  margin-top: 10px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.examples-label {
  font-size: 12px;
  color: #98a2b3;
}

.example-tag {
  cursor: pointer;
}

.empty-card {
  padding: 18px 20px;
  color: #4b5563;
  font-size: 13px;
  line-height: 1.9;
}

.empty-title {
  font-weight: 600;
  color: #1f2937;
  margin-bottom: 6px;
}

.answer-card {
  padding: 16px 20px 20px;
}

.answer-meta {
  display: flex;
  gap: 18px;
  font-size: 12px;
  color: #7b8794;
  margin-bottom: 10px;
}

.meta-warn {
  color: #d97706;
}

.meta-cost {
  margin-left: auto;
}

.cite-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 14px;
}

.cite-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  background: #f8fafc;
  border: 1px solid #eef2f7;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
}

.cite-item:hover {
  border-color: #c7d2fe;
  background: #f4f6ff;
}

.cite-no {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.cite-text {
  flex: 1;
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-heading {
  color: #6b7280;
}

.cite-score {
  font-size: 11px;
  color: #98a2b3;
}

.answer-body {
  font-size: 14px;
  line-height: 1.9;
  color: #1f2937;
  min-height: 24px;
}

.typing {
  color: #4f46e5;
}

.answer-error {
  margin-top: 12px;
}
</style>
