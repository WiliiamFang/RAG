<template>
  <div class="element-page">
    <!-- 顶部：阶段一产物，先选知识库与文档，再抽图 -->
    <div class="card element-head">
      <el-select v-model="kbId" placeholder="选择知识库" style="width: 220px" @change="onKbChange">
        <el-option v-for="item in kbList" :key="item.id" :label="item.name" :value="item.id" />
      </el-select>
      <el-select v-model="documentId" placeholder="选择文档（PDF）" style="width: 300px" @change="loadElements">
        <el-option v-for="item in docList" :key="item.id" :label="item.name" :value="item.id" />
      </el-select>
      <el-button type="primary" :loading="ingesting" @click="ingest">抽取图片并向量化</el-button>
      <el-tag :type="enabled ? 'success' : 'info'" effect="plain">
        {{ enabled ? 'v2 已开启' : 'v2 未开启（ENABLE_GRAPHRAG=false）' }}
      </el-tag>
    </div>

    <!-- 检索区：文字找图走同一个多模态空间，以图搜图直接传图 -->
    <div class="card element-search">
      <el-input
        v-model="searchText"
        placeholder="文字找图，例如：系统架构图 / 报价表截图"
        style="width: 380px"
        @keyup.enter="searchByText"
      />
      <el-button type="primary" plain :loading="searching" @click="searchByText">文字找图</el-button>
      <el-upload :show-file-list="false" :auto-upload="false" accept="image/*" :on-change="onImageChange">
        <el-button type="warning" plain :loading="searching">以图搜图</el-button>
      </el-upload>
      <el-button v-if="searched" text @click="resetSearch">清除检索结果</el-button>
      <span v-if="searched" class="hint">按相似度排序，分数越高越接近</span>
    </div>

    <div v-if="!rows.length" class="card element-empty">
      <el-empty description="还没有图片元素。选一篇 PDF 点「抽取图片并向量化」，或在下方切换文档查看" />
    </div>

    <div v-else class="element-grid">
      <div v-for="row in rows" :key="row.id" class="element-card">
        <div class="thumb-wrap">
          <img :src="imageUrl(row)" :alt="row.caption || '图片元素'" loading="lazy" />
        </div>
        <div class="element-meta">
          <span class="page">第 {{ row.page_no }} 页</span>
          <el-tag size="small" :type="statusType(row.vector_status)" effect="plain">{{ row.vector_status }}</el-tag>
          <span v-if="row.score !== undefined" class="score">{{ (row.score * 100).toFixed(1) }}%</span>
        </div>
        <div class="element-sub">
          <el-tooltip v-if="row.vector_error" :content="row.vector_error" placement="top">
            <span class="error">查看失败原因</span>
          </el-tooltip>
          <span v-else>{{ row.width }} × {{ row.height }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import request from '@/utils/request.js'

const kbList = ref([])
const docList = ref([])
const kbId = ref(null)
const documentId = ref(null)
const rows = ref([])
const enabled = ref(true)
const ingesting = ref(false)
const searching = ref(false)
const searched = ref(false)
const searchText = ref('')

const token = () => {
  const user = JSON.parse(localStorage.getItem('xm-user') || '{}')
  return user.token || ''
}

// 图片接口要鉴权，<img> 带不了请求头，所以把 token 拼在查询串里
const imageUrl = (row) => `${import.meta.env.VITE_BASE_URL}${row.url}?token=${token()}`

const statusType = (status) => {
  if (status === '已完成') return 'success'
  if (status === '失败') return 'danger'
  return 'info'
}

const loadHealth = async () => {
  const res = await request.get('/graph/health')
  enabled.value = !!(res.data && res.data.enabled)
}

const loadKb = async () => {
  const res = await request.get('/knowledgeBase/selectAll')
  kbList.value = res.data || []
  if (!kbId.value && kbList.value.length) {
    kbId.value = kbList.value[0].id
    await loadDocs()
  }
}

const loadDocs = async () => {
  documentId.value = null
  rows.value = []
  if (!kbId.value) return
  const res = await request.get('/knowledgeDocument/selectPage', {
    params: { kbId: kbId.value, page_num: 1, page_size: 50 }
  })
  docList.value = (res.data && res.data.list ? res.data.list : []).filter((item) => item.file_type === 'pdf')
}

const onKbChange = () => loadDocs()

const loadElements = async () => {
  if (!documentId.value) {
    rows.value = []
    return
  }
  const res = await request.get('/graph/element/list', {
    params: { document_id: documentId.value, page_num: 1, page_size: 60 }
  })
  rows.value = (res.data && res.data.list) || []
  searched.value = false
}

const ingest = async () => {
  if (!documentId.value) {
    ElMessage.warning('先选一篇 PDF 文档')
    return
  }
  ingesting.value = true
  try {
    const res = await request.post(`/graph/element/ingest/${documentId.value}`)
    const data = res.data || {}
    ElMessage.success(`抽到 ${data.elements} 张图，已向量化 ${data.vectorized} 张`)
    if (data.message && data.message !== '完成') ElMessage.info(data.message)
    await loadElements()
  } finally {
    ingesting.value = false
  }
}

const searchByText = async () => {
  if (!searchText.value.trim()) {
    ElMessage.warning('先输入要搜的文字')
    return
  }
  searching.value = true
  try {
    const res = await request.post('/graph/element/search_text', {
      query: searchText.value.trim(),
      document_id: documentId.value || null,
      limit: 24
    })
    rows.value = res.data || []
    searched.value = true
  } finally {
    searching.value = false
  }
}

const onImageChange = async (uploadFile) => {
  const file = uploadFile.raw
  if (!file) return
  searching.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    if (documentId.value) form.append('document_id', documentId.value)
    form.append('limit', 24)
    const res = await request.post('/graph/element/search_image', form, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
    rows.value = res.data || []
    searched.value = true
  } finally {
    searching.value = false
  }
}

const resetSearch = () => loadElements()

onMounted(async () => {
  await loadHealth()
  await loadKb()
})
</script>

<style scoped>
.element-page {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.element-head,
.element-search {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.hint {
  color: #909399;
  font-size: 12px;
}
.element-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
}
.element-card {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  overflow: hidden;
  transition: box-shadow 0.2s;
}
.element-card:hover {
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.08);
}
.thumb-wrap {
  height: 160px;
  background: #f5f7fa;
  display: flex;
  align-items: center;
  justify-content: center;
}
.thumb-wrap img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
.element-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px 0;
  font-size: 13px;
}
.score {
  margin-left: auto;
  color: #409eff;
  font-weight: 600;
}
.element-sub {
  padding: 4px 10px 10px;
  font-size: 12px;
  color: #909399;
}
.error {
  color: #f56c6c;
  cursor: help;
}
</style>
