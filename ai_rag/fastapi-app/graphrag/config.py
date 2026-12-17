"""v2 模块的运行时开关。

原则：v2 默认关闭，关闭时 v1 的路由、表、启动流程与现在完全一致。
打开后才挂载 `graphrag.api` 下的路由，因此上线顺序是「先部署、再改开关」，
不需要因为一次发布会把两套功能绑在一起。

环境变量：
    ENABLE_GRAPHRAG=true|false   总开关，默认 false
"""

import os


def _flag(name: str, default: str = "false") -> bool:
    """把环境变量解析成布尔值，接受 true/1/yes/on 四种写法。"""
    return str(os.getenv(name, default)).strip().lower() in {"1", "true", "yes", "on"}


# 总开关：为 True 时才注册 /graph 与 /research 路由
GRAPHRAG_ENABLED = _flag("ENABLE_GRAPHRAG")

# 模块版本号，健康检查与前端「关于」共用，避免两处各写一份
GRAPHRAG_VERSION = "2.0.0-p0"

# 三个子系统的成熟度，P0 阶段都是 False，随分期推进逐个打开
GRAPHRAG_STAGES = {
    "element": False,   # P1 多模态元素
    "graph": False,     # P2 知识图谱
    "research": False,  # P3 研究 Harness
}
