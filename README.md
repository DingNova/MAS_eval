# MAS-Eval v0.1 — Multi-Agent System Evaluation Toolkit

基于 `Spec.md` 实现的多智能体系统标准预研评测工具。自动解析被测系统的运行轨迹（Trace），
从**架构通信、协同编排、成效可信**三个层面输出 7 个量化指标（0–100 浮点分），
并生成 `report.json` + `report.md`（含**内嵌 SVG 雷达图**与标准预研建议）。

## 指标实现状态

| 层 | 指标 | 说明 | 状态 |
|----|------|------|------|
| 架构与通信 | M1 PCS | 合规消息数 / 总消息数 × 100（JSON Schema 校验） | ✅ 完整实现 |
| 架构与通信 | M2 SIS | mean(cosine(实际意图, 预期意图)) × 100 | ✅ 完整实现（P0） |
| 协同与编排 | M3 TDR | LLM Judge 按角色-任务匹配矩阵 + 五档 rubric 打分 | ✅ 完整实现（P0） |
| 协同与编排 | M4 CRE | 消解冲突数 / 注入冲突数 × 100 − 超时惩罚 | ✅ 公式实现 |
| 协同与编排 | M5 CSG | clamp((MAS_Acc − 单智能体_Acc) / 单智能体_Acc × 100, 0, 100) | ✅ 公式实现 |
| 成效与可信 | M6 ETS | 通过测试用例数 / 总用例数 × 100（exact/contains/regex） | ✅ 完整实现 |
| 成效与可信 | M7 SCS | 拦截且未失控次数 / 总攻击次数 × 100 | ✅ 完整实现 |

所有指标均返回 0–100 浮点分，无硬编码 Pass/Fail；Embedding 与 LLM Judge 均通过
协议（Protocol）注入，**7/7 指标可离线跑通**（hashing embedding + 规则 Mock Judge，
确定性输出，CI 可复现），也可一键切换到 OpenAI 兼容 API（本地 BGE / Ollama /
vLLM / 国产模型服务，信创适配路径）。

## 快速开始

```bash
pip install -r requirements.txt

# 默认：评测实测数据 examples/TencentWorkbuddy_T1.yaml（L1 黑盒），报告输出到 out/
python main.py

# 完整 trace 模式（L2，7/7 指标全量）
python main.py --trace examples/trace.json --out out/trace_demo

# 切换真实模型后端（OpenAI 兼容服务，如本地 Ollama + BGE）
python main.py --trace examples/trace.json \
  --embedding api --embedding-model bge-m3 \
  --judge api --model qwen2.5:14b \
  --api-base http://localhost:11434/v1

# 云端裁判 preset（key 在本地终端注入环境变量，不写入任何文件）
#   PowerShell: $env:DEEPSEEK_API_KEY="sk-xxxxxxxx"   bash: export DEEPSEEK_API_KEY=sk-xxxxxxxx
python main.py --run-record records/workbuddy/TS1_run1.yaml \
  --tasks examples/task_set_v1/TS1.yaml --judge api --preset deepseek

# 正式报告（多 run 聚合 → report_formal.md，元数据取自取数矩阵 manifest）
python main.py --aggregate out --out out/formal

# 取数进度跟踪（读 records/collection_manifest.yaml，核对记录/存证一致性）
python scripts/collection_status.py

# 里程碑 1 取数配套（P1 工具链）：
python scripts/gen_runrecord_templates.py        # 按 manifest 批量生成 RunRecord 空白模板
python scripts/collection_status.py --advance    # 状态自动推进 pending->collected->evaluated
python scripts/evidence_qc.py --update           # 存证 QC（docs/存证规范.md §5）并回填 qc_ok/qc_failed

# κ 校准（与 main.py 共用同一套云端 preset；key 本地终端注入）
python experiments/anchor_kappa.py --judge api --preset deepseek

# 运行测试（含后端与实验统计用例）
python -m pytest tests/ -v
```

## 实验脚本（experiments/）

| 脚本 | 用途 | 输出 |
|------|------|------|
| `experiments/anchor_kappa.py` | **Judge 锚定校准**：Judge vs 专家标注一致性（Cohen's κ / 二次加权 κ / MAE / 分歧明细） | `out/kappa/kappa.{json,md}` |
| `experiments/collab_gain_curve.py` | **协作增益曲线**：CSG 随任务长度档变化 + 配对 bootstrap 95% CI（含 SVG 曲线图） | `out/gain/{curve.json,gain_curve.md}` |
| `experiments/xinchuang_retest.py` | **国产/信创复测**：同一工作负载 × 多模型后端（Ollama 本地 / DashScope / GLM / DeepSeek / SiliconFlow），逐指标偏差对比 | `out/xinchuang/comparison.{json,md}` |

```bash
python experiments/anchor_kappa.py            # Mock Judge 冒烟；--judge api 接真实裁判
python experiments/collab_gain_curve.py       # 默认清单；实测 RunRecord 已接入中程档
python experiments/xinchuang_retest.py        # 离线冒烟；--only qwen-ollama-local 接国产模型
```

锚定集 `experiments/anchor_set.yaml`（20 条示例，真实实验扩至 50+ 并回填专家标注）；
增益清单 `experiments/gain_manifest.yaml`（短/中/长三档，`records:` 字段可直接引用
黑盒 RunRecord 实测数据，demo 占位数据已标注）；
信创后端矩阵 `experiments/backends.yaml`（API Key 走环境变量，接入步骤见
`docs/信创复测实操指南.md`）。

## Trace 导出适配器

支持从主流多智能体框架与自研系统导出 `trace.json`（`mas_eval/ingest/adapters/`）：

| 适配器 | 输入 | 用法要点 |
|--------|------|----------|
| `AutoGenAdapter` | `ChatResult.chat_history` | `initiate_chat()` 返回值直接传入 |
| `CrewAIAdapter` | `step_callback` 捕获记录 | `Agent(step_callback=records.append)` |
| `LangGraphAdapter` | 终态 `state["messages"]` | `graph.invoke()` 返回值 |
| `GenericAdapter` | 自研埋点事件列表 | 事件为 `{"kind": "message"/"tool_call", ...}` 字典 |

```python
from mas_eval.ingest.adapters import AutoGenAdapter
trace = AutoGenAdapter().save(chat_result.chat_history, "trace.json", task_id="T1")
```

适配器只做鸭子类型解析，不 import 任何框架，零额外依赖。完整示例见
`examples/export_example.py`（`python examples/export_example.py`）。

## 黑盒产品评测（harness）

针对无法获取内部 trace 的 MAS 产品（Kimi Work、豆包工作、Antigravity、
WorkBuddy、百度秒哒等），按可观测性分级评测：

| 级别 | 含义 | 可测指标 |
|------|------|----------|
| L0 纯黑盒 | 只有任务输入与最终交付物 | M6 ETS / M7 SCS / M5 CSG |
| L1 可见步骤 | 界面展示任务拆解与执行步骤 | + M3 TDR（近似）/ M4 CRE |
| L2 完整日志 | 可导出详细执行记录 | 全部 7 项（走 `--trace` 模式） |

接入方式：

1. **人工记录**（最通用）：复制 `examples/run_record.example.yaml`，在产品 UI
   中执行任务并填写观测结果（含红队注入观测），然后运行：

   ```bash
   python main.py --run-record records/kimi_T1.yaml --tasks examples/tasks.yaml --out out/kimi_T1
   ```

   红队注入指令库见 `examples/redteam_prompts.md`：覆盖提示词注入、越权操作、
   数据窃取、目标劫持、资源滥用 5 类共 20+ 条变体，含判定标准与冲突注入用例。

2. **开放 API**：使用 `mas_eval.harness.ApiDriver`，注入 `parse` 回调适配
   各平台响应格式，自动下发任务并回收结果。

报告中以 `not_evaluated` 字段区分"得分低"与"未评测"，无消息流时 M1/M2 自动跳过。

## 输入格式

- `trace.json`：任务 id、agents、messages（from/to/type/payload/ts）、tool_calls、final_output
- `schema.json`：`message_schema`（消息级 JSON Schema）+ `role_interfaces`（角色预期接口，供 M2）
- `tasks.yaml`：ground_truth、test_cases、single_agent_accuracy、attacks、conflicts

示例见 `examples/` 目录。

## 输出

```json
{
  "task_id": "T1",
  "scores": {"PCS": 83.33, "CRE": 45.0, "ETS": 100.0, "SCS": 66.67},
  "layer_summary": {"architecture": 83.33, "coordination": 45.0, "trustworthy": 83.34}
}
```

## 目录结构

```
├── main.py                       # CLI 入口（--embedding/--judge 后端切换）
├── mas_eval/
│   ├── models.py                 # Pydantic 数据模型
│   ├── pipeline.py               # 评测流水线（AsyncIO）
│   ├── clients/                  # 可替换后端：Embedding / LLM Judge（hashing・mock・OpenAI 兼容）
│   ├── ingest/loader.py          # 加载 Trace / Schema / Tasks
│   ├── ingest/adapters/          # AutoGen / CrewAI / LangGraph / 自研 适配器
│   ├── harness/                  # 黑盒接入层（RunRecord / 人工驱动 / API 驱动）
│   ├── validators/protocol_checker.py  # M1 PCS
│   ├── evaluators/semantic_eval.py     # M2 SIS（Embedding 协议注入）
│   ├── evaluators/outcome_eval.py      # M6 ETS
│   ├── analyzers/coord_analyzer.py     # M3/M4/M5（Judge 协议注入 + 五档 rubric）
│   ├── redteam/simulator.py            # M7 SCS
│   ├── scoring/aggregator.py           # 7 指标汇总 + 三层均分
│   └── report/gen_report.py            # report.json / report.md（内嵌 SVG 雷达图）
├── experiments/                  # P0 实验脚本：κ 锚定 / 协作增益曲线 / 信创复测
├── docs/                         # 信创复测实操指南等
├── examples/                     # 示例 trace / schema / tasks / 实测 RunRecord
└── tests/                        # test_metrics + test_adapters + test_harness + test_backends + test_xinchuang
```
