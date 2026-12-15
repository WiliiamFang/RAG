<template>
  <div class="wiki-page">
    <!-- 顶部：空间切换 + 统计。数据来自 /wiki/space/list -->
    <div class="wiki-head">
      <div class="wiki-head-left">
        <el-select v-model="spaceId" class="wiki-space-select" @change="onSpaceChange">
          <el-option v-for="item in spaces" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <div v-if="currentSpace" class="wiki-stats">
          <span class="stat"><b>{{ currentSpace.page_count }}</b> 页</span>
          <span class="stat"><b>{{ currentSpace.section_count }}</b> 小节</span>
          <span class="stat">
            覆盖 <b>{{ currentSpace.chunk_covered }}/{{ currentSpace.chunk_total }}</b> 片段
          </span>
          <el-tag size="small" :type="currentSpace.coverage >= 0.9 ? 'success' : 'warning'" effect="plain">
            覆盖率 {{ (currentSpace.coverage * 100).toFixed(0) }}%
          </el-tag>
        </div>
      </div>
      <el-tag v-if="currentSpace" size="small" type="info" effect="plain">
        来源知识库：{{ currentSpace.kb_name }} · {{ currentSpace.build_mode === 'SKELETON' ? '离线骨架' : currentSpace.build_mode }}
      </el-tag>
    </div>

    <div class="wiki-body">
      <!-- 左侧页面树 -->
      <div class="wiki-side">
        <el-input v-model="keyword" placeholder="搜索页面标题/关键词" clearable @input="loadPages" />
        <div class="page-list">
          <div
            v-for="page in pages"
            :key="page.id"
            class="page-item"
            :class="{ active: page.id === activePageId }"
            @click="openPage(page.id)"
          >
            <div class="page-title">{{ page.title }}</div>
            <div class="page-meta">
              <span>{{ page.section_count }} 小节</span>
              <span>{{ page.char_count }} 字</span>
              <span v-if="page.source_doc_count">{{ page.source_doc_count }} 篇文档</span>
            </div>
          </div>
          <el-empty v-if="!pages.length" description="这个空间还没有页面" :image-size="80" />
        </div>
      </div>

      <!-- 右侧正文 -->
      <div class="wiki-main">
        <template v-if="detail">
          <div class="doc-head">
            <h2>{{ detail.page.title }}</h2>
            <div class="doc-tags">
              <el-tag size="small" effect="plain">{{ detail.page.page_type }}</el-tag>
              <el-tag size="small" type="info" effect="plain">{{ detail.page.status }}</el-tag>
              <span class="doc-meta">{{ detail.sections.length }} 小节 · {{ detail.page.char_count }} 字</span>
            </div>
            <p v-if="detail.page.summary" class="doc-summary">{{ detail.page.summary }}</p>
          </div>

          <!-- 正文按小节渲染：小节标题来自 LLM 归纳，正文是该节的清洗稿 -->
          <div class="doc-body">
            <section v-for="section in detail.sections" :key="section.id" :id="`sec-${section.id}`" class="doc-section">
              <h3 class="doc-section-title">{{ section.heading }}</h3>
              <MarkdownText :content="section.content_md" />
            </section>
          </div>

          <!-- 出处：每个小节引用了哪些原始片段，点开能看全文 -->
          <div class="source-block">
            <div class="source-block-title">内容出处（{{ totalSources }} 条片段）</div>
            <el-collapse>
              <el-collapse-item v-for="section in sectionsWithSources" :key="section.id" :name="section.id">
                <template #title>
                  <span class="source-heading">{{ section.heading }}</span>
                  <el-tag size="small" effect="plain" class="source-count">{{ section.sources.length }} 条</el-tag>
                </template>
                <div v-for="src in section.sources" :key="src.chunk_id" class="source-row">
                  <div class="source-row-head">
                    <span class="source-doc">{{ src.document_name || '未知文档' }}</span>
                    <span class="source-pos">片段 #{{ src.chunk_id }}</span>
                    <el-button link type="primary" size="small" @click="showFullSource(src.chunk_id)">
                      查看原文
                    </el-button>
                  </div>
                  <div class="source-excerpt">{{ src.excerpt }}…</div>
                </div>
              </el-collapse-item>
            </el-collapse>
          </div>

          <div class="doc-foot">
            <el-button v-if="detail.prev" link @click="openPage(detail.prev.id)">← {{ detail.prev.title }}</el-button>
            <span v-else></span>
            <el-button v-if="detail.next" link @click="openPage(detail.next.id)">{{ detail.next.title }} →</el-button>
          </div>
        </template>
        <el-empty v-else description="从左侧选择一个页面" />
      </div>
    </div>

    <!-- 原文弹窗：点“查看原文”时按小节取完整片段内容 -->
    <el-dialog v-model="sourceDialog" title="原文片段" width="60%">
      <div class="full-source">
        <div class="full-source-meta">
          <span>{{ fullSource.document_name }}</span>
          <span>片段 #{{ fullSource.chunk_id }}</span>
          <span v-if="fullSource.chunk_index !== null && fullSource.chunk_index !== undefined">
            序号 {{ fullSource.chunk_index }}
          </span>
        </div>
        <pre class="full-source-text">{{ fullSource.content }}</pre>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import request from '@/utils/request.js'
import MarkdownText from '@/components/MarkdownText.vue'

const route = useRoute()

const spaces = ref([])
const spaceId = ref(null)
const pages = ref([])
const keyword = ref('')
const activePageId = ref(null)
const detail = ref(null)
const sourceDialog = ref(false)
const fullSource = ref({})

const currentSpace = computed(() => spaces.value.find(item => item.id === spaceId.value) || null)
// 只展示真的有出处的分割，空小节不占折叠面板的位置
const sectionsWithSources = computed(() => (detail.value?.sections || []).filter(s => s.sources.length))
const totalSources = computed(() =>
  (detail.value?.sections || []).reduce((sum, s) => sum + s.sources.length, 0)
)

const loadSpaces = () => {
  request.get('/wiki/space/list').then(res => {
    spaces.value = res.data || []
    // 带 page 参数从问答页跳过来时，空间由详情决定，不能先默认选第一个，
    // 否则两个请求会互相覆盖，最后打开的是第一个空间的首页
    const deepPage = Number(route.query.page || 0)
    if (!spaceId.value && !deepPage && spaces.value.length) {
      spaceId.value = spaces.value[0].id
      loadPages()
    }
  })
}

const loadPages = () => {
  if (!spaceId.value) return
  request.get('/wiki/page/list', { params: { space_id: spaceId.value, keyword: keyword.value } }).then(res => {
    pages.value = res.data || []
    // 只在还没有选中页时自动打开第一条；已有目标页（含深链）就别抢
    if (pages.value.length && !activePageId.value) {
      openPage(pages.value[0].id)
    }
    if (!pages.value.length) {
      detail.value = null
      activePageId.value = null
    }
  })
}

const onSpaceChange = () => {
  activePageId.value = null
  detail.value = null
  loadPages()
}

const openPage = (id) => {
  activePageId.value = id
  request.get('/wiki/page/detail/' + id).then(res => {
    detail.value = res.data
  })
}

const showFullSource = (chunkId) => {
  // 详情接口只回 120 字摘要，全文按小节取；这里用当前页所有小节的第一个匹配
  const section = (detail.value?.sections || []).find(s => s.sources.some(src => src.chunk_id === chunkId))
  if (!section) return
  request.get('/wiki/section/sources/' + section.id).then(res => {
    const hit = (res.data || []).find(item => item.chunk_id === chunkId)
    if (!hit) {
      ElMessage.warning('未找到该片段')
      return
    }
    fullSource.value = hit
    sourceDialog.value = true
  })
}

// 从 Wiki 问答点引用跳过来时带 page / sec 两个参数：
// 先按 page_id 取详情拿到 space_id，再切空间、开页面，最后把目标小节滚进视野
const openFromQuery = () => {
  const pageId = Number(route.query.page || 0)
  if (!pageId) return
  request.get('/wiki/page/detail/' + pageId).then(res => {
    const data = res.data
    if (!data?.page) return
    spaceId.value = data.space?.id || data.page.space_id
    loadPages()
    openPage(pageId)
    const secId = Number(route.query.sec || 0)
    if (!secId) return
    // 详情是异步回来的，正文渲染要再等一帧；最多重试 6 次（约 1.8 秒）
    let tries = 0
    const locate = () => {
      const el = document.getElementById('sec-' + secId)
      if (!el) {
        if (tries++ < 6) setTimeout(locate, 300)
        return
      }
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
      el.classList.add('sec-flash')
      setTimeout(() => el.classList.remove('sec-flash'), 1800)
    }
    setTimeout(locate, 300)
  })
}

loadSpaces()
openFromQuery()
</script>

<style scoped>
.wiki-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 100px);
  gap: 12px;
}

.wiki-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.wiki-head-left {
  display: flex;
  align-items: center;
  gap: 16px;
}

.wiki-space-select {
  width: 260px;
}

.wiki-stats {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 13px;
  color: #606266;
}

.wiki-stats .stat b {
  color: #303133;
}

.wiki-body {
  flex: 1;
  display: flex;
  gap: 12px;
  min-height: 0;
}

.wiki-side {
  width: 320px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: #fff;
  border-radius: 8px;
  padding: 12px;
  min-height: 0;
}

.page-list {
  flex: 1;
  overflow-y: auto;
}

.page-item {
  padding: 10px;
  border-radius: 6px;
  cursor: pointer;
  border-left: 3px solid transparent;
}

.page-item:hover {
  background: #f5f7fa;
}

.page-item.active {
  background: #ecf5ff;
  border-left-color: #409eff;
}

.page-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}

.page-meta {
  margin-top: 4px;
  display: flex;
  gap: 10px;
  font-size: 12px;
  color: #909399;
}

.wiki-main {
  flex: 1;
  overflow-y: auto;
  background: #fff;
  border-radius: 8px;
  padding: 20px 28px 40px;
  min-height: 0;
}

.doc-head h2 {
  margin: 0 0 8px;
  font-size: 22px;
}

.doc-tags {
  display: flex;
  align-items: center;
  gap: 8px;
}

.doc-meta {
  font-size: 12px;
  color: #909399;
}

.doc-summary {
  margin: 12px 0 0;
  padding: 10px 12px;
  background: #f5f7fa;
  border-left: 3px solid #409eff;
  color: #606266;
  font-size: 13px;
  border-radius: 4px;
}

.doc-body {
  margin-top: 16px;
}

/* 小节之间留白 + 左侧竖线，长页面扫读时能分清层级 */
.doc-section {
  padding: 4px 0 18px 0;
  border-bottom: 1px solid #f2f3f5;
  /* 从问答页跳过来时滚到顶部，留出吸顶条的高度 */
  scroll-margin-top: 12px;

  &:last-child {
    border-bottom: none;
    padding-bottom: 0;
  }
}

/* 跳转命中的小节闪一下，否则滚过去也看不出落在哪 */
.doc-section.sec-flash {
  background: #eef4ff;
  transition: background 0.4s ease;
}

.doc-section-title {
  margin: 18px 0 10px;
  padding-left: 10px;
  border-left: 3px solid #409eff;
  font-size: 17px;
  font-weight: 600;
  color: #1f2329;
  line-height: 1.4;
}

.source-block {
  margin-top: 28px;
  border-top: 1px dashed #e4e7ed;
  padding-top: 16px;
}

.source-block-title {
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 8px;
}

.source-heading {
  font-size: 13px;
}

.source-count {
  margin-left: 8px;
}

.source-row {
  padding: 10px 0;
  border-bottom: 1px solid #f2f3f5;
}

.source-row-head {
  display: flex;
  align-items: center;
  gap: 12px;
}

.source-doc {
  font-size: 13px;
  font-weight: 600;
}

.source-pos {
  font-size: 12px;
  color: #909399;
}

.source-excerpt {
  margin-top: 6px;
  font-size: 13px;
  color: #606266;
  line-height: 1.7;
}

.doc-foot {
  margin-top: 24px;
  display: flex;
  justify-content: space-between;
}

.full-source-meta {
  display: flex;
  gap: 14px;
  font-size: 12px;
  color: #909399;
  margin-bottom: 8px;
}

.full-source-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.8;
  background: #f7f8fa;
  padding: 12px;
  border-radius: 6px;
  max-height: 60vh;
  overflow-y: auto;
}
</style>
