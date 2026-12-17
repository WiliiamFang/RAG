"""v2 模块：GraphRAG 多模态知识库与知识图谱研究平台。

这个包是 v1（RAG 知识库平台）之上的第二套产品能力，按「同仓库、新模块、开关隔离」
的方式演进，不修改 v1 的表结构与既有路由。约定见 docs/v2-boundaries.md：

    /graph/*     多模态元素、知识图谱
    /research/*  专题研究 Harness
    element_* / kg_* / research_*   表前缀
"""
