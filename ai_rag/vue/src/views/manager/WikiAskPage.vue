<template>
  <div class="wa">
    <!-- 顶栏：范围 + 规模，先让人知道“答案背后有多少内容” -->
    <header class="wa-head">
      <div class="wa-brand">
        <span class="wa-mark">W</span>
        <div class="wa-brand-text">
          <h1>Wiki 问答</h1>
          <p>只依据 Wiki 小节作答 · 每条结论都能回到原文</p>
        </div>
      </div>
      <div class="wa-head-right">
        <el-select v-model="spaceId" class="space-select" :disabled="streaming" @change="onSpaceChange">
          <el-option label="全部知识库" :value="0" />
          <el-option v-for="s in spaces" :key="s.id" :label="s.kb_name || s.name" :value="s.id" />
        </el-select>
        <span v-if="scopeStats" class="scope-stat">{{ scopeStats.pages }} 页 · {{ scopeStats.sections }} 小节</span>
        <button class="ghost-btn" :disabled="streaming || !messages.length" @click="resetChat">新对话</button>
      </div>
    </header>

    <div class="wa-body">
      <!-- 左栏：知识空间 -->
      <aside class="wa-rail">
        <p class="rail-label">知识空间</p>
        <button class="rail-item" :class="{ active: spaceId === 0 }" @click="pickSpace(0)">
          <span class="rail-name">全部知识库</span>
          <span class="rail-meta">{{ totalPages }} 页</span>
        </button>
        <button
            v-for="s in spaces"
            :key="s.id"
            class="rail-item"
            :class="{ active: spaceId === s.id }"
            @click="pickSpace(s.id)"
        >
          <span class="rail-name">{{ s.kb_name || s.name }}</span>
          <span class="rail-meta">
            {{ s.page_count }} 页 · {{ s.section_count }} 节
            <i class="dot" :class="{ full: (s.coverage || 0) >= 0.999 }" :title="coverageText(s)"></i>
          </span>
        </button>
        <p class="rail-hint">内容是「Wiki 知识库」里已生成的页面。新文档切分、向量化后，到 Wiki 页面重建即可在这里提问。</p>
      </aside>

      <!-- 主区 -->
      <main ref="chatRef" class="wa-chat">
        <div v-if="!messages.length" class="hero">
          <span class="hero-mark">W</span>
          <h2>把知识库当成一个懂业务的同事来问</h2>
          <p class="hero-sub">回答只来自已生成的 Wiki 小节，带编号引用；点引用能直接回到原文核对。</p>
          <div class="hero-cards">
            <button v-for="item in suggestions" :key="item" class="hero-card" @click="send(item)">
              <span class="hero-card-q">{{ item }}</span>
              <span class="hero-card-a">基于 Wiki 回答 →</span>
            </button>
          </div>
        </div>

        <div v-for="(msg, index) in messages" :key="index" class="msg" :class="msg.role">
          <template v-if="msg.role === 'user'">
            <div class="bubble-user">{{ msg.content }}</div>
          </template>
          <template v-else>
            <div class="avatar">W</div>
            <div class="answer">
              <div class="answer-head">
                <span class="answer-name">Wiki 助手</span>
                <span v-if="msg.citations.length" class="answer-meta">引用 {{ msg.citations.length }} 节</span>
                <span v-if="msg.chunks" class="answer-meta">命中 {{ msg.chunks }} 片段</span>
                <span v-if="msg.cost" class="answer-meta">{{ (msg.cost / 1000).toFixed(1) }}s</span>
                <!-- 成本：本次生成 + 引用页面的知识库写入价，按 DeepSeek 官网价估算 -->
                <span v-if="msg.price" class="answer-meta">
                  ¥{{ money(msg.price) }}<template v-if="msg.kbCost"> + 知识库 ¥{{ money(msg.kbCost) }}</template>
                  · {{ msg.promptTokens || 0 }}/{{ msg.completionTokens || 0 }} tokens
                </span>
                <span v-if="msg.stopped" class="answer-meta">已停止</span>
              </div>

              <div v-if="msg.streaming && !msg.content" class="thinking">
                <i></i><i></i><i></i><span>正在检索 Wiki 小节…</span>
              </div>

              <div class="answer-body" @click="onCiteClick($event, msg)">
                <MarkdownText :content="msg.content" cite />
                <span v-if="msg.streaming && msg.content" class="typing"></span>
              </div>

              <p v-if="msg.error" class="answer-error">{{ msg.error }}</p>

              <!-- 来源卡片：编号与正文 [n] 对齐，点开是抽屉预览 -->
              <div v-if="msg.citations.length" class="sources">
                <div class="sources-head">
                  <span>参考来源</span>
                  <button class="link-btn" @click="openList(msg.citations)">全部展开</button>
                </div>
                <div class="source-grid">
                  <button
                      v-for="c in msg.citations"
                      :key="c.section_id"
                      class="cite-item"
                      :title="c.heading"
                      @click="openDrawer(c)"
                  >
                    <span class="cite-no">{{ c.no }}</span>
                    <span class="cite-main">
                      <span class="cite-title">{{ c.page_title }}</span>
                      <span class="cite-sub">{{ c.heading }}</span>
                      <span class="cite-bar"><i :style="{ width: scoreWidth(c.score) }"></i></span>
                    </span>
                    <span class="cite-score">{{ (c.score || 0).toFixed(2) }}</span>
                  </button>
                </div>
              </div>

              <div v-if="!msg.streaming" class="answer-actions">
                <button class="link-btn" @click="copy(msg)">复制</button>
                <button v-if="msg.runId" class="link-btn" @click="openRun(msg.runId)">查看链路</button>
                <button v-if="index === messages.length - 1 && msg.content" class="link-btn" @click="regenerate(index)">
                  重新生成
                </button>
              </div>

              <!-- 追问建议：借 Perplexity 的 follow-up chips -->
              <div v-if="!msg.streaming && index === messages.length - 1 && msg.followUps.length" class="follow-ups">
                <button v-for="q in msg.followUps" :key="q" class="follow-chip" @click="send(q)">{{ q }}</button>
              </div>
            </div>
          </template>
        </div>
        <div ref="bottomRef"></div>
      </main>
    </div>

    <!-- 输入区 -->
    <footer class="wa-composer">
      <div class="composer-box">
        <el-input
            v-model="question"
            class="ask-input"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 5 }"
            resize="none"
            placeholder="问点什么，Enter 发送，Shift + Enter 换行"
            @keydown.enter.exact.prevent="onEnter"
            @keydown.esc="stop"
        />
        <el-button v-if="!streaming" type="primary" class="ask-btn" :disabled="!question.trim()" @click="onEnter">
          发送
        </el-button>
        <el-button v-else class="ask-btn stop" @click="stop">停止</el-button>
      </div>
      <p class="composer-hint">回答由模型依据 Wiki 小节生成，重要信息请点引用回到原文核对。</p>
    </footer>

    <!-- 来源抽屉 -->
    <el-drawer v-model="drawerOpen" :size="480" :with-header="false" class="source-drawer" destroy-on-close>
      <div v-if="activeCite" class="drawer">
        <div class="drawer-head">
          <span class="cite-no big">{{ activeCite.no }}</span>
          <div class="drawer-title">
            <h3>{{ activeCite.page_title }}</h3>
            <p>{{ activeCite.heading }}</p>
          </div>
          <span class="drawer-score">{{ (activeCite.score || 0).toFixed(2) }}</span>
        </div>
        <div class="drawer-meta">
          <span>{{ activeCite.space_name || '知识库' }}</span>
          <span v-if="activeCite.source_doc_count">来源 {{ activeCite.source_doc_count }} 篇文档</span>
          <span>{{ activeCite.char_count || 0 }} 字小节</span>
        </div>
        <div class="drawer-body">{{ activeCite.excerpt || '（该小节没有可预览的正文）' }}</div>
        <div class="drawer-foot">
          <el-button class="ask-btn" type="primary" @click="openInWiki(activeCite)">在 Wiki 中打开原文</el-button>
        </div>
      </div>
      <div v-else-if="drawerList.length" class="drawer-list">
        <h3 class="drawer-list-title">本次引用的 {{ drawerList.length }} 个小节</h3>
        <button v-for="c in drawerList" :key="c.section_id" class="drawer-list-item" @click="openDrawer(c)">
          <span class="cite-no">{{ c.no }}</span>
          <span class="cite-main">
            <span class="cite-title">{{ c.page_title }}</span>
            <span class="cite-sub">{{ c.heading }}</span>
          </span>
          <span class="cite-score">{{ (c.score || 0).toFixed(2) }}</span>
        </button>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import MarkdownText from '@/components/MarkdownText.vue'
import request from '@/utils/request'
import { streamPost } from '@/utils/sse'

const route = useRoute()
const router = useRouter()

const spaces = ref([])
const spaceId = ref(0)
const question = ref('')
const messages = ref([])
const streaming = ref(false)
const chatRef = ref(null)
const bottomRef = ref(null)
const controller = ref(null)
const spacePages = ref([])
const drawerOpen = ref(false)
const activeCite = ref(null)
const drawerList = ref([])

const scopeStats = computed(() => {
  if (!spaces.value.length) {
    return null
  }
  if (!spaceId.value) {
    return {
      pages: spaces.value.reduce((sum, s) => sum + (s.page_count || 0), 0),
      sections: spaces.value.reduce((sum, s) => sum + (s.section_count || 0), 0)
    }
  }
  const space = spaces.value.find((s) => s.id === spaceId.value)
  return space ? { pages: space.page_count || 0, sections: space.section_count || 0 } : null
})

const totalPages = computed(() => spaces.value.reduce((sum, s) => sum + (s.page_count || 0), 0))

const suggestions = computed(() => {
  const list = spacePages.value.slice(0, 2).map((p) => `《${p.title}》主要讲了什么？`)
  if (list.length < 2) {
    list.push('设备出现故障怎么申请售后维修？')
  }
  list.push('新员工入职需要准备哪些材料？')
  return list.slice(0, 3)
})

function scoreWidth(score) {
  return `${Math.max(4, Math.round((score || 0) * 100))}%`
}

function coverageText(space) {
  return `覆盖 ${Math.round((space.coverage || 0) * 100)}%`
}

async function loadSpaces() {
  const res = await request.get('/wiki/space/list')
  spaces.value = res.data || []
  const wanted = Number(route.query.space || 0)
  if (wanted && spaces.value.some((s) => s.id === wanted)) {
    spaceId.value = wanted
  }
}

async function loadPages() {
  if (!spaceId.value) {
    spacePages.value = []
    return
  }
  const res = await request.get('/wiki/page/list', { params: { space_id: spaceId.value } })
  spacePages.value = (res.data || []).slice(0, 3)
}

function pickSpace(id) {
  if (streaming.value) {
    ElMessage.info('先等当前回答结束再切换知识范围')
    return
  }
  spaceId.value = id
  onSpaceChange()
}

function onSpaceChange() {
  loadPages()
  if (messages.value.length) {
    resetChat()
  }
}

function resetChat() {
  messages.value = []
  question.value = ''
}

function onEnter() {
  const text = question.value.trim()
  if (!text || streaming.value) {
    return
  }
  send(text)
}

function historyOf() {
  return messages.value
      .filter((m) => m.content && !m.error)
      .slice(-6)
      .map((m) => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.content }))
}

function followUpsOf(citations) {  const titles = [...new Set(citations.map((c) => c.page_title).filter(Boolean))]
  const list = titles.slice(0, 2).map((t) => `《${t}》还有哪些补充规定？`)
  list.push('这个流程有没有例外情况？')
  return list.slice(0, 3)
}

async function send(text) {
  if (streaming.value) {
    return
  }
  const prior = historyOf()
  messages.value.push({ role: 'user', content: text })
  // reactive：流式 delta 是对同一对象的增量赋值，普通对象不会触发 Vue 重渲染，
  // 页面就会表现成“等 done 时一次性蹦出来”。
  const msg = reactive({
    role: 'assistant',
    content: '',
    citations: [],
    chunks: 0,
    cost: 0,
    runId: 0,
    streaming: true,
    stopped: false,
    error: '',
    followUps: []
  })
  messages.value.push(msg)
  question.value = ''
  streaming.value = true
  controller.value = new AbortController()
  scrollToBottom()

  try {
    await streamPost(
        '/wiki/ask',
        { question: text, space_id: spaceId.value || null, history: prior },
        (event, data) => {
          if (event === 'citations') {
            msg.citations = data.sections || []
            msg.chunks = data.chunks || 0
          } else if (event === 'delta') {
            msg.content += data.text || ''
            scrollToBottom()
          } else if (event === 'done') {
            msg.streaming = false
            msg.cost = data.cost_millis || 0
            msg.price = data.cost || 0
            msg.kbCost = data.kb_cost || 0
            msg.promptTokens = data.prompt_tokens || 0
            msg.completionTokens = data.completion_tokens || 0
            msg.chunks = data.chunks ?? msg.chunks
            msg.runId = data.run_id || 0
            msg.followUps = followUpsOf(msg.citations)
          } else if (event === 'error') {
            msg.error = data.message || '回答失败'
            msg.streaming = false
          }
        },
        controller.value.signal
    )
  } catch (err) {
    if (err && err.name === 'AbortError') {
      msg.stopped = true
    } else {
      msg.error = '连接中断，请重试'
    }
  } finally {
    msg.streaming = false
    streaming.value = false
  }
}

// 金额很小，保留 6 位后去掉末尾 0
function money(value) {
  const n = Number(value || 0)
  if (!n) return '0'
  return n.toFixed(6).replace(/0+$/, '').replace(/\.$/, '')
}

function stop() {
  controller.value?.abort()}

function openRun(runId) {
  router.push({ path: '/manager/wikiRun', query: { run: runId } })
}

function regenerate(index) {
  if (streaming.value) {
    return
  }
  const userMsg = messages.value[index - 1]
  if (!userMsg || userMsg.role !== 'user') {
    return
  }
  messages.value.splice(index - 1)
  send(userMsg.content)
}

function openDrawer(cite) {
  activeCite.value = cite
  drawerList.value = []
  drawerOpen.value = true
}

function openList(list) {
  activeCite.value = null
  drawerList.value = list
  drawerOpen.value = true
}

function openInWiki(cite) {
  drawerOpen.value = false
  router.push({ path: '/manager/wiki', query: { page: cite.page_id, sec: cite.section_id } })
}

function onCiteClick(event, msg) {
  const sup = event.target.closest('sup[data-no]')
  if (!sup) {
    return
  }
  const no = Number(sup.dataset.no)
  const cite = msg.citations.find((item) => item.no === no)
  if (cite) {
    openDrawer(cite)
  }
}

async function copy(msg) {
  try {
    await navigator.clipboard.writeText(msg.content)
    ElMessage.success('已复制')
  } catch (err) {
    ElMessage.warning('复制失败，请手动选择文本')
  }
}

function scrollToBottom() {
  nextTick(() => {
    const box = chatRef.value
    if (!box) {
      return
    }
    if (box.scrollHeight - box.scrollTop - box.clientHeight > 200) {
      return
    }
    box.scrollTop = box.scrollHeight
  })
}

onMounted(async () => {
  await loadSpaces()
  await loadPages()
})
</script>

<style scoped>
.wa {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 96px);
  min-height: 560px;
  background: #f6f7fb;
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid #eceef5;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.wa-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 20px;
  background: #fff;
  border-bottom: 1px solid #eef0f6;
}

.wa-brand {
  display: flex;
  align-items: center;
  gap: 10px;
}

.wa-mark,
.hero-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(135deg, #6366f1, #4338ca);
  color: #fff;
  font-weight: 700;
  font-size: 16px;
}

.wa-brand-text h1 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: #111827;
}

.wa-brand-text p {
  margin: 2px 0 0;
  font-size: 12px;
  color: #8a94a6;
}

.wa-head-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.space-select {
  width: 220px;
}

.scope-stat {
  font-size: 12px;
  color: #6b7280;
  background: #f3f4f6;
  border-radius: 6px;
  padding: 4px 8px;
}

.ghost-btn {
  border: 1px solid #e5e7eb;
  background: #fff;
  color: #4b5563;
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
}

.ghost-btn:disabled {
  color: #c0c6d4;
  cursor: not-allowed;
}

.wa-body {
  flex: 1;
  display: flex;
  min-height: 0;
}

.wa-rail {
  width: 220px;
  flex: none;
  border-right: 1px solid #eef0f6;
  background: #fff;
  padding: 14px 10px;
  overflow-y: auto;
}

.rail-label {
  margin: 0 6px 8px;
  font-size: 11px;
  letter-spacing: 0.08em;
  color: #9aa3b2;
  text-transform: uppercase;
}

.rail-item {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 9px 10px;
  margin-bottom: 4px;
  border: 0;
  border-radius: 9px;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.rail-item:hover {
  background: #f5f6fa;
}

.rail-item.active {
  background: #eef2ff;
}

.rail-name {
  font-size: 13px;
  color: #1f2937;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rail-item.active .rail-name {
  color: #4338ca;
}

.rail-meta {
  font-size: 11px;
  color: #98a2b3;
  display: flex;
  align-items: center;
  gap: 6px;
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #f59e0b;
}

.dot.full {
  background: #10b981;
}

.rail-hint {
  margin: 14px 6px 0;
  font-size: 11px;
  line-height: 1.6;
  color: #b0b8c6;
}

.wa-chat {
  flex: 1;
  overflow-y: auto;
  padding: 24px 28px 8px;
  scroll-behavior: smooth;
}

.hero {
  max-width: 680px;
  margin: 6vh auto 0;
  text-align: center;
}

.hero-mark {
  width: 46px;
  height: 46px;
  border-radius: 13px;
  font-size: 20px;
}

.hero h2 {
  margin: 16px 0 8px;
  font-size: 20px;
  color: #111827;
}

.hero-sub {
  margin: 0 auto;
  max-width: 520px;
  font-size: 13px;
  line-height: 1.7;
  color: #7b8494;
}

.hero-cards {
  margin-top: 22px;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 10px;
  text-align: left;
}

.hero-card {
  border: 1px solid #e8ebf3;
  background: #fff;
  border-radius: 12px;
  padding: 12px 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: all 0.15s;
}

.hero-card:hover {
  border-color: #c7d2fe;
  box-shadow: 0 6px 16px rgba(79, 70, 229, 0.08);
}

.hero-card-q {
  font-size: 13px;
  color: #1f2937;
  line-height: 1.5;
}

.hero-card-a {
  font-size: 11px;
  color: #6366f1;
}

.msg {
  max-width: 860px;
  margin: 0 auto 22px;
}

.msg.user {
  display: flex;
  justify-content: flex-end;
}

.bubble-user {
  max-width: 70%;
  background: linear-gradient(135deg, #6366f1, #4f46e5);
  color: #fff;
  padding: 10px 14px;
  border-radius: 14px 14px 4px 14px;
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.msg.assistant {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.avatar {
  flex: none;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: #eef2ff;
  color: #4338ca;
  font-weight: 700;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 2px;
}

.answer {
  flex: 1;
  min-width: 0;
}

.answer-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}

.answer-name {
  font-size: 12px;
  font-weight: 600;
  color: #374151;
}

.answer-meta {
  font-size: 11px;
  color: #9aa3b2;
}

.thinking {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 14px 16px;
  background: #fff;
  border: 1px solid #eceef5;
  border-radius: 4px 14px 14px 14px;
  font-size: 12px;
  color: #8a94a6;
}

.thinking i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #a5b4fc;
  animation: bounce 1.2s infinite ease-in-out;
}

.thinking i:nth-child(2) {
  animation-delay: 0.15s;
}

.thinking i:nth-child(3) {
  animation-delay: 0.3s;
  margin-right: 6px;
}

@keyframes bounce {
  0%, 80%, 100% {
    transform: translateY(0);
  }
  40% {
    transform: translateY(-4px);
  }
}

.answer-body {
  background: #fff;
  border: 1px solid #eceef5;
  border-radius: 4px 14px 14px 14px;
  padding: 14px 16px;
  font-size: 14px;
  color: #1f2937;
}

.answer-body :deep(.md-body) {
  font-size: 14px;
  line-height: 1.8;
}

.typing {
  display: inline-block;
  width: 7px;
  height: 15px;
  margin-left: 2px;
  vertical-align: -2px;
  background: #6366f1;
  border-radius: 2px;
  animation: blink 1s steps(2, start) infinite;
}

@keyframes blink {
  to {
    visibility: hidden;
  }
}

.answer-error {
  margin: 8px 0 0;
  font-size: 12px;
  color: #d97706;
}

.sources {
  margin-top: 10px;
  background: #fbfcfe;
  border: 1px solid #eef1f7;
  border-radius: 12px;
  padding: 10px 12px;
}

.sources-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  color: #8a94a6;
  margin-bottom: 8px;
}

.source-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 8px;
}

.cite-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  border: 1px solid #e9edf5;
  background: #fff;
  border-radius: 10px;
  padding: 8px 10px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s;
}

.cite-item:hover {
  border-color: #c7d2fe;
}

.cite-no {
  flex: none;
  width: 18px;
  height: 18px;
  border-radius: 5px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.cite-no.big {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  font-size: 13px;
}

.cite-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.cite-title {
  font-size: 12px;
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-sub {
  font-size: 11px;
  color: #98a2b3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-bar {
  height: 3px;
  background: #eef1f7;
  border-radius: 2px;
  margin-top: 4px;
  overflow: hidden;
}

.cite-bar i {
  display: block;
  height: 100%;
  background: #a5b4fc;
}

.cite-score {
  flex: none;
  font-size: 11px;
  color: #9aa3b2;
  margin-top: 1px;
}

.answer-actions {
  display: flex;
  gap: 14px;
  margin-top: 8px;
  padding-left: 2px;
}

.link-btn {
  border: 0;
  background: none;
  padding: 0;
  font-size: 12px;
  color: #8a94a6;
  cursor: pointer;
}

.link-btn:hover {
  color: #4f46e5;
}

.follow-ups {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.follow-chip {
  border: 1px solid #e3e7f5;
  background: #fff;
  color: #4f46e5;
  font-size: 12px;
  border-radius: 999px;
  padding: 5px 12px;
  cursor: pointer;
}

.follow-chip:hover {
  background: #eef2ff;
}

.wa-composer {
  padding: 12px 28px 16px;
  background: linear-gradient(180deg, rgba(246, 247, 251, 0), #f6f7fb 30%);
}

.composer-box {
  max-width: 860px;
  margin: 0 auto;
  display: flex;
  align-items: flex-end;
  gap: 10px;
  background: #fff;
  border: 1px solid #e3e7f0;
  border-radius: 14px;
  padding: 8px 8px 8px 14px;
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.05);
}

.composer-box:focus-within {
  border-color: #c7d2fe;
  box-shadow: 0 6px 20px rgba(79, 70, 229, 0.1);
}

.ask-input {
  flex: 1;
}

.ask-input :deep(.el-textarea__inner) {
  border: 0;
  box-shadow: none;
  padding: 6px 0;
  font-size: 14px;
  background: transparent;
}

.ask-btn {
  flex: none;
  border-radius: 9px;
  padding: 9px 18px;
}

.ask-btn.stop {
  color: #b45309;
  border-color: #fde68a;
  background: #fffbeb;
}

.composer-hint {
  max-width: 860px;
  margin: 8px auto 0;
  font-size: 11px;
  color: #b0b8c6;
  text-align: center;
}

.drawer {
  padding: 4px 22px 22px;
}

.drawer-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding-top: 6px;
}

.drawer-title {
  flex: 1;
  min-width: 0;
}

.drawer-title h3 {
  margin: 0;
  font-size: 16px;
  color: #111827;
}

.drawer-title p {
  margin: 4px 0 0;
  font-size: 12px;
  color: #8a94a6;
}

.drawer-score {
  font-size: 12px;
  color: #6b7280;
  background: #f3f4f6;
  border-radius: 6px;
  padding: 3px 8px;
}

.drawer-meta {
  display: flex;
  gap: 12px;
  margin-top: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid #eef0f6;
  font-size: 11px;
  color: #9aa3b2;
}

.drawer-body {
  margin-top: 14px;
  font-size: 13px;
  line-height: 1.9;
  color: #374151;
  white-space: pre-wrap;
}

.drawer-foot {
  margin-top: 20px;
}

.drawer-list {
  padding: 8px 22px;
}

.drawer-list-title {
  margin: 0 0 12px;
  font-size: 14px;
  color: #111827;
}

.drawer-list-item {
  width: 100%;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 0;
  border: 0;
  border-bottom: 1px solid #f0f2f8;
  background: none;
  text-align: left;
  cursor: pointer;
}

/* 窄屏：左栏收起、回答占满，来源卡片单列 */
@media (max-width: 1100px) {
  .wa-rail {
    display: none;
  }

  .wa-chat,
  .wa-composer {
    padding-left: 16px;
    padding-right: 16px;
  }
}

@media (max-width: 720px) {
  .wa-head {
    flex-wrap: wrap;
    gap: 10px;
  }

  .space-select {
    width: 150px;
  }

  .scope-stat {
    display: none;
  }

  .hero {
    margin-top: 3vh;
  }

  .bubble-user {
    max-width: 88%;
  }

  .source-grid {
    grid-template-columns: 1fr;
  }
}
</style>
