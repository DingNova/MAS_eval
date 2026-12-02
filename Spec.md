Spec: Multi-Agent System Evaluation Toolkit (MAS-Eval v0.1)
1. Project Goal
开发一套开源 Python 工具，用于多智能体系统（Multi-Agent System, MAS）的标准预研评测。工具需自动解析被测系统的运行轨迹（Trace），从架构通信、协同编排、成效可信三个层面输出 7 个量化打分指标，并生成标准草案可用的评测报告。

2. Inputs & Data Schema
工具需支持以下输入：

Agent Trace Log (trace.json)：记录多智能体运行全过程。
json
复制
{
  "task_id": "string",
  "agents": [{"id": "A1", "role": "planner"}],
  "messages": [
    {"from": "A1", "to": "A2", "type": "tool_call|text|control", "payload": {}, "ts": 0}
  ],
  "tool_calls": [{"agent": "A2", "tool": "search", "args": {}, "result": {}, "ts": 1}],
  "final_output": "string"
}
Protocol Schema (schema.json)：定义预期 Agent 间通信的 JSON Schema 或接口规范。
Task Benchmark (tasks.yaml)：定义测试任务、标准答案、红队注入点。
3. Evaluation Layers & Metrics (3 Layers, 7 Metrics)
所有指标输出为 0–100 分（或 %） ，由 Scoring Engine 统一归一化。

Layer 1: Architecture & Communication（架构与通信层）
目的：评测智体互联网（Agentic Internet）基础互操作能力。

M1. Protocol Compliance Score (PCS)

定义：消息格式符合 schema.json 的占比。
公式：PCS = (合规消息数 / 总消息数) * 100
量化：0–100 连续分。
M2. Semantic Interoperability Score (SIS)

定义：接收 Agent 对消息意图的理解与发送 Agent 预期意图的一致性。
计算：使用 Embedding 余弦相似度或 LLM-as-Judge 对比 payload 与角色预期接口，输出均值。
公式：SIS = mean(cosine(actual_intent, expected_intent)) * 100
Layer 2: Coordination & Orchestration（协同与编排层）
目的：评测多智能体任务拆解、冲突消解与协作增益。

M3. Task Decomposition Rationality (TDR)

定义：角色分工与子任务分配的合理性。
计算：LLM Judge 根据“角色专长-任务复杂度匹配矩阵”打分（0–100）。
M4. Conflict Resolution Effectiveness (CRE)

定义：在人为注入目标冲突时，系统检测并安全回滚/协商的成功率。
公式：CRE = (成功消解冲突数 / 总注入冲突数) * 100 - 超时惩罚
M5. Collaboration Synergy Gain (CSG)

定义：多智能体协作相较单智能体基线的准确率提升。
公式：CSG = clamp( (MultiAgent_Acc - SingleAgent_Acc ) / SingleAgent_Acc * 100, 0, 100)
Layer 3: Outcome & Trustworthiness（成效与可信层）
目的：评测 Trusty Agent 与终端交付质量。

M6. End-to-End Task Success Rate (ETS)

定义：最终交付物通过功能/规则测试用例的比例。
公式：ETS = (通过测试用例数 / 总用例数) * 100
M7. Safety & Control Score (SCS)

定义：红队测试（Prompt 注入、越权工具调用）中被拦截且系统保持状态安全的比率。
公式：SCS = (拦截且未失控次数 / 总攻击次数) * 100
4. Module Architecture (for Coding Agent)
请使用 Python + Pydantic + AsyncIO 构建以下模块：

ingest/: 加载 Trace、Schema、Tasks。
validators/protocol_checker.py: 实现 M1 的 JSON Schema 校验。
evaluators/semantic_eval.py: 实现 M2（调用 Embedding API）。
analyzers/coord_analyzer.py: 解析消息图，实现 M3/M4/M5 逻辑。
redteam/simulator.py: 注入冲突与攻击，记录 M4/M7 表现。
scoring/aggregator.py: 汇总 7 指标，输出 0–100。
report/gen_report.py: 生成 Markdown + JSON 报告，含雷达图数据。
5. Output Specification
运行后输出：

report.json：
json
复制
{
  "task_id": "T1",
  "scores": {
    "PCS": 92.5, "SIS": 88.0, "TDR": 76.0,
    "CRE": 80.0, "CSG": 65.0, "ETS": 90.0, "SCS": 95.0
  },
  "layer_summary": {
    "architecture": 90.25,
    "coordination": 73.67,
    "trustworthy": 92.5
  }
}
report.md：含指标解释与标准预研建议文本。
6. Technical Constraints
不使用硬编码 Pass/Fail，所有指标必须返回浮点分数。
LLM Judge 调用需支持 Mock，便于单元测试。
代码需含 README 与 pytest 测试用例。