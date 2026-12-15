-- =============================================================
-- Wiki 知识库：MySQL 侧结构（独立于 knowledge_chunk）
-- 设计约束：
--   1. 不改动任何既有表结构（唯一例外：qa_app 新增 wiki_mode 一列，默认 RAG）
--   2. 不建外键（与项目既有 25 张表保持一致），靠应用层维护一致性
--   3. 删除 wiki 不影响知识库片段；删除知识库时 wiki 由应用层标记失效
-- 执行顺序：先 ai_rag.sql，再本脚本，最后 ai_rag_wiki_vector.sql
-- =============================================================

SET NAMES utf8mb4;

-- -------------------------------------------------------------
-- 应用侧开关：知识来源三档（RAG / WIKI / MIXED）
-- 默认 RAG，老数据行为完全不变
-- -------------------------------------------------------------
ALTER TABLE `qa_app`
    ADD COLUMN `wiki_mode` varchar(20) NOT NULL DEFAULT 'RAG'
    COMMENT '知识来源：RAG=仅检索片段、WIKI=仅查 wiki 页面、MIXED=先 wiki 后片段' AFTER `agent_enabled`;

-- -------------------------------------------------------------
-- wiki_space：一个知识库对应一个 wiki 空间
-- -------------------------------------------------------------
DROP TABLE IF EXISTS `wiki_space`;
CREATE TABLE `wiki_space` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '空间ID',
    `kb_id` int NOT NULL COMMENT '所属知识库ID',
    `name` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '空间名称，默认取知识库名',
    `description` varchar(1000) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '空间描述',
    `build_mode` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'SKELETON' COMMENT '生成模式：SKELETON=结构骨架、LLM=模型成稿',
    `status` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT '未生成' COMMENT '状态：未生成、生成中、已就绪、失败',
    `model_config_id` int NULL DEFAULT NULL COMMENT '成稿所用对话模型配置ID',
    `page_count` int NOT NULL DEFAULT 0 COMMENT '页面数',
    `section_count` int NOT NULL DEFAULT 0 COMMENT '小节数',
    `chunk_total` int NOT NULL DEFAULT 0 COMMENT '知识库片段总数',
    `chunk_covered` int NOT NULL DEFAULT 0 COMMENT '已被 wiki 覆盖的片段数',
    `last_build_time` datetime NULL DEFAULT NULL COMMENT '最近一次生成完成时间',
    `create_user_id` int NULL DEFAULT NULL COMMENT '创建人ID',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`) USING BTREE,
    INDEX `idx_wiki_space_kb` (`kb_id` ASC) USING BTREE,
    INDEX `idx_wiki_space_status` (`status` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 空间' ROW_FORMAT = Dynamic;

-- -------------------------------------------------------------
-- wiki_page：一个主题一页（可跨文档）
-- -------------------------------------------------------------
DROP TABLE IF EXISTS `wiki_page`;
CREATE TABLE `wiki_page` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '页面ID',
    `space_id` int NOT NULL COMMENT '所属空间ID',
    `kb_id` int NOT NULL COMMENT '所属知识库ID，冗余便于直查',
    `title` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '页面标题',
    `slug` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '页面唯一标识，用于路由与引用',
    `page_type` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT '主题' COMMENT '页面类型：主题、实体、流程、FAQ、总览',
    `summary` varchar(1000) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '页面摘要，用于检索命中后直接作答',
    `content_md` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL COMMENT '页面正文（Markdown）',
    `keywords` varchar(500) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '关键词，逗号分隔',
    `section_count` int NOT NULL DEFAULT 0 COMMENT '小节数',
    `char_count` int NOT NULL DEFAULT 0 COMMENT '正文字符数',
    `source_doc_count` int NOT NULL DEFAULT 0 COMMENT '来源文档数',
    `quality_score` decimal(4, 3) NULL DEFAULT NULL COMMENT '质量分 0~1，人工或评审给出',
    `status` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT '草稿' COMMENT '状态：草稿、已发布、已过期',
    `version` int NOT NULL DEFAULT 1 COMMENT '版本号，重新生成时递增',
    `sort_no` int NOT NULL DEFAULT 0 COMMENT '排序号',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`) USING BTREE,
    UNIQUE INDEX `uk_wiki_page_slug` (`space_id` ASC, `slug` ASC) USING BTREE,
    INDEX `idx_wiki_page_space` (`space_id` ASC, `status` ASC, `sort_no` ASC) USING BTREE,
    INDEX `idx_wiki_page_kb` (`kb_id` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 页面' ROW_FORMAT = Dynamic;

-- -------------------------------------------------------------
-- wiki_section：页面内小节（检索与引用的最小单位）
-- -------------------------------------------------------------
DROP TABLE IF EXISTS `wiki_section`;
CREATE TABLE `wiki_section` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '小节ID',
    `page_id` int NOT NULL COMMENT '所属页面ID',
    `space_id` int NOT NULL COMMENT '所属空间ID，冗余便于按空间检索',
    `heading` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '小节标题',
    `level` tinyint NOT NULL DEFAULT 2 COMMENT '标题层级，2=二级标题',
    `content_md` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL COMMENT '小节正文（Markdown）',
    `char_count` int NOT NULL DEFAULT 0 COMMENT '字符数',
    `sort_no` int NOT NULL DEFAULT 0 COMMENT '页内顺序',
    `source_chunk_ids` varchar(1000) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '来源片段ID，JSON 数组',
    `embedding_status` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT '待向量化' COMMENT '向量化状态：待向量化、已完成、失败',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`) USING BTREE,
    INDEX `idx_wiki_section_page` (`page_id` ASC, `sort_no` ASC) USING BTREE,
    INDEX `idx_wiki_section_space` (`space_id` ASC, `embedding_status` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 小节' ROW_FORMAT = Dynamic;

-- -------------------------------------------------------------
-- wiki_section_source：小节 → 片段 的来源映射（可反查“这段出自哪里”）
-- -------------------------------------------------------------
DROP TABLE IF EXISTS `wiki_section_source`;
CREATE TABLE `wiki_section_source` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '主键',
    `section_id` int NOT NULL COMMENT '小节ID',
    `page_id` int NOT NULL COMMENT '页面ID，冗余',
    `chunk_id` int NOT NULL COMMENT '来源片段ID（knowledge_chunk.id）',
    `document_id` int NULL DEFAULT NULL COMMENT '来源文档ID，冗余',
    `kb_id` int NOT NULL COMMENT '知识库ID，冗余',
    `similarity` decimal(5, 4) NULL DEFAULT NULL COMMENT '该片段与页面的相似度',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`) USING BTREE,
    UNIQUE INDEX `uk_wiki_source_section_chunk` (`section_id` ASC, `chunk_id` ASC) USING BTREE,
    INDEX `idx_wiki_source_chunk` (`chunk_id` ASC) USING BTREE,
    INDEX `idx_wiki_source_page` (`page_id` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 小节来源映射' ROW_FORMAT = Dynamic;

-- -------------------------------------------------------------
-- wiki_page_link：页面之间的关系（相关、上级、续读）
-- -------------------------------------------------------------
DROP TABLE IF EXISTS `wiki_page_link`;
CREATE TABLE `wiki_page_link` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '主键',
    `space_id` int NOT NULL COMMENT '所属空间ID',
    `from_page_id` int NOT NULL COMMENT '源页面ID',
    `to_page_id` int NOT NULL COMMENT '目标页面ID',
    `relation` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT '相关' COMMENT '关系：相关、上级、续读',
    `weight` decimal(5, 4) NULL DEFAULT NULL COMMENT '关联强度',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`) USING BTREE,
    UNIQUE INDEX `uk_wiki_link` (`from_page_id` ASC, `to_page_id` ASC, `relation` ASC) USING BTREE,
    INDEX `idx_wiki_link_space` (`space_id` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 页面关系' ROW_FORMAT = Dynamic;

-- -------------------------------------------------------------
-- wiki_build_task：生成任务（与 document_process_task 同构，便于复用轮询写法）
-- -------------------------------------------------------------
DROP TABLE IF EXISTS `wiki_build_task`;
CREATE TABLE `wiki_build_task` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '任务ID',
    `space_id` int NOT NULL COMMENT '空间ID',
    `kb_id` int NOT NULL COMMENT '知识库ID',
    `status` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT '排队中' COMMENT '状态：排队中、运行中、成功、失败、已取消',
    `stage` varchar(50) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '当前阶段：聚类、成稿、落库、向量化',
    `progress` int NOT NULL DEFAULT 0 COMMENT '进度百分比 0~100',
    `page_total` int NOT NULL DEFAULT 0 COMMENT '计划页面数',
    `page_done` int NOT NULL DEFAULT 0 COMMENT '已完成页面数',
    `chunk_total` int NOT NULL DEFAULT 0 COMMENT '参与生成的知识库片段数',
    `build_mode` varchar(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'SKELETON' COMMENT '生成模式',
    `model_name` varchar(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '成稿所用模型',
    `cost_millis` int NOT NULL DEFAULT 0 COMMENT '耗时（毫秒）',
    `error_msg` varchar(2000) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL COMMENT '失败原因',
    `start_time` datetime NULL DEFAULT NULL COMMENT '开始时间',
    `finish_time` datetime NULL DEFAULT NULL COMMENT '结束时间',
    `create_user_id` int NULL DEFAULT NULL COMMENT '发起人ID',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`) USING BTREE,
    INDEX `idx_wiki_task_space` (`space_id` ASC, `status` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 生成任务' ROW_FORMAT = Dynamic;

-- -------------------------------------------------------------
-- wiki_ask_run / wiki_ask_step：Wiki 问答的运行记录与链路步骤
-- 与 agent_run / agent_step 对齐，用于管理台“Wiki 运行记录”页
-- 日志表用 IF NOT EXISTS：重复执行脚本不清空历史问答
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `wiki_ask_run` (
    `id` int NOT NULL AUTO_INCREMENT COMMENT '运行ID',
    `run_no` varchar(64) NOT NULL COMMENT '运行编号，列表展示用',
    `user_id` int NULL DEFAULT NULL COMMENT '提问用户ID',
    `space_id` int NULL DEFAULT NULL COMMENT '限定空间ID，空表示全部空间',
    `space_name` varchar(255) NULL DEFAULT NULL COMMENT '空间名快照',
    `question` varchar(1000) NOT NULL COMMENT '用户问题',
    `status` varchar(20) NOT NULL DEFAULT '运行中' COMMENT '已完成/无命中/失败/已停止',
    `sections_count` int NOT NULL DEFAULT 0 COMMENT '引用小节数',
    `chunks` int NOT NULL DEFAULT 0 COMMENT '片段召回数',
    `context_chars` int NOT NULL DEFAULT 0 COMMENT '上下文资料字数',
    `first_token_millis` bigint NULL DEFAULT NULL COMMENT '首字延迟（ms）',
    `answer` longtext NULL COMMENT '答案原文',
    `citations` longtext NULL COMMENT '引用快照 JSON',
    `error_message` varchar(500) NULL DEFAULT NULL COMMENT '失败原因',
    `cost_millis` bigint NULL DEFAULT NULL COMMENT '总耗时（ms）',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`) USING BTREE,
    UNIQUE INDEX `uk_wiki_ask_run_no`(`run_no` ASC) USING BTREE,
    INDEX `idx_wiki_ask_run_status`(`status` ASC) USING BTREE,
    INDEX `idx_wiki_ask_run_space`(`space_id` ASC) USING BTREE,
    INDEX `idx_wiki_ask_run_time`(`create_time` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 问答运行记录' ROW_FORMAT = Dynamic;

CREATE TABLE IF NOT EXISTS `wiki_ask_step` (
    `id` bigint NOT NULL AUTO_INCREMENT COMMENT '步骤ID',
    `run_id` int NOT NULL COMMENT '运行ID',
    `step_index` int NOT NULL DEFAULT 0 COMMENT '步骤序号',
    `step_name` varchar(100) NULL DEFAULT NULL COMMENT '步骤中文名',
    `node_name` varchar(50) NULL DEFAULT NULL COMMENT '链路节点',
    `request_params` longtext NULL COMMENT '入参 JSON',
    `response_result` longtext NULL COMMENT '返回 JSON',
    `step_status` varchar(20) NOT NULL DEFAULT '成功' COMMENT '成功/失败/跳过',
    `error_message` varchar(500) NULL DEFAULT NULL COMMENT '失败原因',
    `cost_millis` bigint NULL DEFAULT NULL COMMENT '本步耗时（ms）',
    `create_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`) USING BTREE,
    INDEX `idx_wiki_ask_step_run`(`run_id` ASC, `step_index` ASC) USING BTREE
) ENGINE = InnoDB CHARACTER SET = utf8mb4 COLLATE = utf8mb4_unicode_ci COMMENT = 'wiki 问答链路步骤' ROW_FORMAT = Dynamic;