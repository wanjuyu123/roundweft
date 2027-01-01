# Held-out v0.0.17：格式分层的研究事件评测

本文记录 v0.0.17 的核心抽取器在一个**由项目内部另一名代理编写、标签预先冻结**的合成语料上的
one-shot 结果。v0.0.16 的 held-out 语料与基准保持原样，不重评、不改标签，
继续作为历史对照，见 [`heldout-v016.md`](heldout-v016.md)。

**复现版本**　请使用 [v0.0.17 源码](https://github.com/wanjuyu123/roundweft/tree/ddf4c44) 和[对应复现步骤](release-readiness.md#historical-benchmarks)。这是项目内部评测，未经过外部机构认证。107 个事件的评分不涵盖自然语言叙事变化、首页摘要或方案参数的新增与删除。

## 1. 结论摘要

- 语料：`heldout-v017-r1`，6 个合成项目、6 个领域、44 轮、**107 个期望事件**；
  其中受支持格式 82 个、陌生格式 25 个。
- 预测：冻结 1 次，**83 个确定事件**（受支持 81、陌生 2），另有 11 个
  `indeterminate`、3 个 `no_change`。
- 官方评分（`evaluate.py` 1.1.0，strict 与 lenient 结果相同）：

| 范围 | expected | predicted | matched | precision | recall | F1 | FP | missed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 总体 | 107 | 83 | 82 | **0.987952** | **0.766355** | **0.863158** | 1 | 25 |
| 受支持格式 | 82 | 81 | 80 | 0.987654 | **0.975610** | **0.981595** | 1 | 2 |
| 陌生格式（含在总体） | 25 | 2 | 2 | 1.000000 | 0.080000 | 0.148148 | 0 | 23 |

- 控制轮：5/5 干净（0 个控制轮误报），6/6 基线轮干净；`no_change` 声明覆盖
  3/5 个控制轮（0.6000），仅用于字节一致、仅日志、仅文档三轮。
- 无法判断：11/97 条预测条目 = **0.113402**；这 11 条全部来自陌生格式项目。
  受支持格式轮次没有 `indeterminate` 或 `no_change` 条目。
- 受支持格式内，只有 2 个漏报：JSON `status` 的 `result_superseded`（核心尚无此
  事件类型），以及一条 TSV 数据表 `row_deleted` 的**目标键映射错误**（核心已正确
  识别该行，见 §5）。其余受支持类型均全部命中：CSV/TSV 数值生命周期、嵌套 JSON、
  Markdown 跨格式关联、claims/questions、protocol/config 参数、Python 方法与模型、
  行/列/文件删除、文件恢复。
- 陌生格式的 25 个期望事件中，只命中 2 个：R 辅助文件删除与 R 主模型文件的字节级
  恢复。YAML/XML 数值生命周期、LaTeX 表格关联与 R 模型/方法事件均未被核心解析。
  这如实反映 v0.0.17 的承诺范围，不能用受支持格式的成绩掩盖。

## 2. 语料与冻结信息

- 项目：`mat_battery_screening`（materials，8 轮/27）、
  `hydro_watershed_balance`（hydrology，7/21）、
  `robo_slam_calibration`（robotics，7/12）、
  `astro_transit_vetting`（astronomy，8/22）、
  `lingo_diachronic_drift`（computational linguistics，unfamiliar，7/14）、
  `archaeo_radiocarbon_chronology`（archaeology，unfamiliar，7/11）。
- 轮次角色：6 个基线、5 个控制、33 个实质轮；共 107 个确定事件、18 种类型。
- 冻结哈希（评分前由语料作者独立校验）：

| 资产 | SHA-256 |
|---|---|
| `evaluation/heldout_v017/corpus/manifest.json` | `f0387c225bf883a5a9a731a3b11fd72b43bce55b5e011bef88d5f0a63259cc65` |
| `evaluation/heldout_v017/expected/expected_events.json` | `a0d2901fc8d7d35a75dda3f24bca332320f7ea064494db836f80089f400977ab` |
| `taxonomy.json` | `26b75ca10269340fef5cafc5744ef1ff722488fcef317d0521e367bde69d4409` |
| `corpus.sha256` 聚合指纹 | `759600925736fb3d98b28aecb25556775f28cd7218eafdac5284612c79e96d1d` |
| `comparison_subset.json` | `957f56c89db0d843e4efbcf423838e866036778b53b6ed278cbc72274f10690d` |
| `package.sha256` | `b5c0ca1ff2450c6086c9ccd72d590fb8c6dc30a431b7e0275cde239e1e5133b5` |

- 评分器：`evaluate.py` 1.1.0，SHA-256
  `8ccf323dbbdf3800403d5fdf65a072c8ce0fc3ef311d99aa0031d3329aa0ed7c`；
  官方运行**启用了冻结校验**，报告 `inputs.corpus_freeze.verified = true`。
- 预测冻结文件：
  `build/heldout-v017/runs/roundweft-core-v017.json`，SHA-256
  `aab3c638ee3992ebbf175cc3fe91b283749084502c0fbc2d32618096860b1461`。
- 官方报告与摘要：
  `build/heldout-v017/runs/heldout_v017_report.json`（SHA-256
  `4e590d055c9f7a0a72f55dcf794501051c917c254170b9677031a88be4210668`）、
  `build/heldout-v017/runs/heldout_v017_summary.txt`（SHA-256
  `82fc60e6d26ad6195bd758c50682cb416ecb8a876ff66c0e3f91200a3bf939fd`）。
- 适配器诊断：`build/heldout-v017/diagnostics.json`（SHA-256
  `ba446e7660ab6674f27d250bb6eb313ac375a0d21cc1153653777b8ef3751f9b`）。

`evaluation/heldout_v017/` 是冻结输入树；`build/heldout-v017/` 下的物化快照、
预测、报告和诊断不进入发布包。语料与评分器已经公开并消耗；后续版本若改变抽取
规则，必须新建 `heldout-v017-r2` 或新的语料修订，不能改写 r1 或根据本报告调参。

## 3. 预测器与冻结流程

预测文件由 `evaluation/heldout_predict_v017.py` 生成。它只做一件事：把
`round_history.build_round_history` 的**现有核心输出**映射到读入格式的 18 类
事件。它**不调用** v0.0.16 的 extended 收集器，也没有适配器侧的 YAML、XML、
LaTeX、R 或 JSON `status` 解析器。

映射范围：

- `result_lifecycle`：结果表（CSV/TSV）数值生命周期、嵌套 JSON 结果数值生命周期、
  `historical_result_restored`、数据表行/列删除；
- `files_removed`、`restored_files`：文件删除、代码/配置与方案文件的字节级恢复；
- `model_changes`：Python AST 模型定义/替换/调用事件；
- `specification_changes`（仅 Python 路径）与 `parameter_changes`：直接编辑的
  Python 常量杠杆、protocol/config 参数；
- `claims_changes`、`structured_questions`：结构化主张与持续开放问题；
- `related_result_groups`：跨文件关联候选。

评审流程与时间线：

1. 语料由独立子代理编写并冻结；主代理不读取 `expected/`、`build_corpus.py` 或
   `comparison_subset.json`。
2. v0.0.17 核心模块（JSON、Markdown、结构化研究记录、叙事候选、跨格式关联、
   首页摘要）按评审要求与 README 合同实现。预测适配器只探测公开 manifest 快照与
   核心输出，不读标签。
3. 冻结前，发现并修补了两个**通用**核心缺口：Markdown 反引号项目符号参数
   （如 ``- `holdout_fraction`: 0.25``）此前不被解析；Python 简单常量赋值杠杆
   （如 `SUBMAP_WINDOW_BASE = 8`）此前不按直接编辑标识符记录。另修补了数据表
   在同时删列时仍应报告稳定首列行删除的通用生命周期规则。它们都有独立单元/集成
   测试，不是针对语料路径或答案的硬编码。
4. 冻结预测文件并记录 SHA-256。
5. 只运行一次官方评分（strict+lenient），保存报告；评分后**没有**再改事件抽取
   规则或重新运行预测。评分后唯一的核心改动是：12 轮 demo 暴露了 mixed 轮叙事
   在已有数值变化时遗漏非 `numeric_modified` 生命周期摘要，因此在 mixed 分支补了
   一句“结果生命周期”摘要并修正 demo 验证；它只影响叙事文本，不改变任何预测事件，
   预测文件未重跑。

说明：这不是“语料作者完全不知道实现思路”的双盲实验。README 公开列出了一致的
机制覆盖与格式清单，实现必然了解这些合同；标签本身对主代理与适配器保持不可见。
因此应把它读作**冻结合同上的一次性验收**，而不是无偏的泛化估计。

## 4. 格式范围成绩

| format | scope | expected | predicted | matched | precision | recall | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| `csv` | supported | 12 | 12 | 12 | 1.0000 | 1.0000 | 1.0000 |
| `tsv` | supported | 3 | 3 | 2 | 0.6667 | 0.6667 | 0.6667 |
| `json_nested` | supported | 31 | 30 | 30 | 1.0000 | 0.9677 | 0.9836 |
| `claims_json` | supported | 3 | 3 | 3 | 1.0000 | 1.0000 | 1.0000 |
| `questions_json` | supported | 5 | 5 | 5 | 1.0000 | 1.0000 | 1.0000 |
| `protocol_md` | supported | 6 | 6 | 6 | 1.0000 | 1.0000 | 1.0000 |
| `config_yaml` | supported | 3 | 3 | 3 | 1.0000 | 1.0000 | 1.0000 |
| `config_toml` | supported | 3 | 3 | 3 | 1.0000 | 1.0000 | 1.0000 |
| `config_json` | supported | 1 | 1 | 1 | 1.0000 | 1.0000 | 1.0000 |
| `python` | supported | 10 | 10 | 10 | 1.0000 | 1.0000 | 1.0000 |
| `cross_format_csv_json` | supported | 1 | 1 | 1 | 1.0000 | 1.0000 | 1.0000 |
| `cross_format_json_markdown` | supported | 3 | 3 | 3 | 1.0000 | 1.0000 | 1.0000 |
| `cross_format_json_markdown_tsv` | supported | 1 | 1 | 1 | 1.0000 | 1.0000 | 1.0000 |
| `r` | unfamiliar | 10 | 2 | 2 | 1.0000 | 0.2000 | 0.3333 |
| `yaml_results` | unfamiliar | 6 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |
| `xml_results` | unfamiliar | 6 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |
| `cross_format_latex_yaml` | unfamiliar | 2 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |
| `cross_format_latex_xml` | unfamiliar | 1 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |

受支持格式的数值项全部命中：CSV/TSV 数值生命周期、嵌套 JSON 字段、
`historical_result_restored`（仅 `numeric → numeric` 的历史返回；`empty → numeric`
仍按 `numeric_from_empty` 记，不重复记历史恢复）、列重排后的按列名比较。
CSV/TSV 的跨格式关联全部命中。`result_superseded` 是唯一完全未实现的受支持类型
（1 个漏报）；TSV 的 `row_deleted` 目标键映射错误见 §5。

## 5. 按类型、领域与错误归因

### 5.1 按类型

| type | expected | predicted | matched | precision | recall |
|---|---:|---:|---:|---:|---:|
| `numeric_added` | 3 | 3 | 3 | 1.0000 | 1.0000 |
| `numeric_modified` | 28 | 20 | 20 | 1.0000 | 0.7143 |
| `numeric_became_empty` | 6 | 5 | 5 | 1.0000 | 0.8333 |
| `numeric_from_empty` | 6 | 5 | 5 | 1.0000 | 0.8333 |
| `historical_result_restored` | 6 | 4 | 4 | 1.0000 | 0.6667 |
| `row_deleted` | 4 | 4 | 3 | 0.7500 | 0.7500 |
| `column_deleted` | 2 | 2 | 2 | 1.0000 | 1.0000 |
| `file_deleted` | 4 | 4 | 4 | 1.0000 | 1.0000 |
| `method_changed` | 13 | 10 | 10 | 1.0000 | 0.7692 |
| `model_definition_changed` | 4 | 2 | 2 | 1.0000 | 0.5000 |
| `model_replaced` | 4 | 2 | 2 | 1.0000 | 0.5000 |
| `model_call_changed` | 4 | 3 | 3 | 1.0000 | 0.7500 |
| `cross_file_related` | 8 | 5 | 5 | 1.0000 | 0.6250 |
| `result_superseded` | 1 | 0 | 0 | 0.0000 | 0.0000 |
| `rollback_candidate` | 4 | 4 | 4 | 1.0000 | 1.0000 |
| `protocol_restored` | 2 | 2 | 2 | 1.0000 | 1.0000 |
| `conclusion_changed` | 3 | 3 | 3 | 1.0000 | 1.0000 |
| `question_persistent` | 5 | 5 | 5 | 1.0000 | 1.0000 |

受支持格式内的失败集中在 `result_superseded`（1）和 `row_deleted` 的适配器目标键
错误（1）。其余类型在受支持格式中全对；陌生格式的漏报主要出现在
`numeric_modified`（8）、`numeric_became_empty`（1）、`numeric_from_empty`（1）、
`historical_result_restored`（2）、`method_changed`（3）、三类模型事件（5）、
`cross_file_related`（3）、`row_deleted`（1）。

### 5.2 按领域

| domain | expected | predicted | matched | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| materials_science | 27 | 26 | 26 | 1.0000 | 0.9630 | 0.9811 |
| hydrology | 21 | 21 | 20 | 0.9524 | 0.9524 | 0.9524 |
| robotics | 12 | 12 | 12 | 1.0000 | 1.0000 | 1.0000 |
| astronomy | 22 | 22 | 22 | 1.0000 | 1.0000 | 1.0000 |
| computational_linguistics | 14 | 2 | 2 | 1.0000 | 0.1429 | 0.2500 |
| archaeology | 11 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |

材料学的唯一漏报是 `result_superseded`；水文学的唯一 FP/漏报对是 TSV 行删除的
`row_key` 映射；机器人学与天文学全部命中。两个陌生格式项目只有 R 文件删除与 R
文件恢复两处命中。

### 5.3 错误归因（strict；lenient 相同）

- 未配对误报：**1**，归因为 `target_error`；没有 `type_error`、`no_corresponding_expected`、
  `duplicate`、`out_of_scope`、`control_round` 或 `baseline_round` 误报。
- 漏报：**25**，其中 `omitted` 24、`target_error` 1；没有 `type_error` 或
  `type_and_target_error`。
- 唯一的 target_error 对：
  - 期望：`hydro_watershed_balance` 第 04 轮 `row_deleted`
    `{"path": "data/catchments.tsv", "row_key": "HZ-07"}`；
  - 预测：同轮 `row_deleted`，但 `row_key` 为
    `"HZ-07\t96.8\tpasture\t11.5"`（整行文本）。
  - 原因：核心 `result_lifecycle` 已正确输出
    `row_key="catchment_id=HZ-07"`、`locator="row=3"`；适配器复用 v0.0.16 的
    `_core_row_key` 时优先按 `locator=row=3` 读取上一轮文件，并用**逗号** CSV
    reader 解析 **TSV** 行，于是把整行当成首列。该缺陷在**评分后**定位；按冻结
    纪律没有在 r1 上修补或重新评分。它属于适配器目标键映射，不是核心没有发现行删除。
- 其余 24 个漏报全部是未实现/不承诺的格式或 `result_superseded`：
  - `result_superseded` ×1（受支持）；
  - R 模型/方法/删除/恢复 ×10，其中 R 文件删除与恢复 2 个已命中，余 8 个漏报；
  - YAML 数值 ×6、XML 数值 ×6、LaTeX↔YAML 关联 ×2、LaTeX↔XML 关联 ×1；
  - 加上上述 TSV 行删除配对错误。

### 5.4 无法判断与无变化声明

- `indeterminate`：11 条，占全部 97 条预测条目的 **11.3402%**。全部出现在陌生格式
  项目：`lingo_diachronic_drift` 第 2、3、5、6、7 轮，
  `archaeo_radiocarbon_chronology` 第 2、3、4、5、6、7 轮。规则是：只要本轮有
  R/YAML/XML/LaTeX 文件变化，就明确标记“无法判断”，不把核心未解析的格式说成
  “无变化”。`indeterminate` 不计入 precision/recall。
- `no_change`：3 条，均为控制轮（水文学第 07 轮字节一致、机器人学第 06 轮仅日志、
  语言学第 04 轮仅 README/docs）；控制轮覆盖 3/5。材料学第 04 轮（Python
  format-only 注释/空白）与考古学第 05 轮（R format-only）没有 `no_change`
  声明：前者字节改变但核心识别为无研究事件，后者按陌生格式记 `indeterminate`。
- 控制轮没有确定事件误报；基线轮 6/6 干净。`no_change` 与 `indeterminate` 均不
  计入 precision/recall。

## 6. 与 v0.0.16 历史基准的关系

| 版本 | 语料 | 核预测数 | 期望数 | precision | recall | F1 | 控制轮误报 |
|---|---|---:|---:|---:|---:|---:|---:|
| v0.0.16 | heldout-v016-r1（5 项目/34 轮/81 事件） | 18 | 81 | 1.0000 | 0.2222 | 0.3636 | 0/5 |
| v0.0.17 | heldout-v017-r1（6 项目/44 轮/107 事件） | 83 | 107 | 0.9880 | 0.7664 | 0.8632 | 0/5 |

两次语料的域、格式、机制与标签不同，**不是同一测试集上的提升**；v0.0.16 的
22.22% 仍作为历史基准保留。该对比只说明 v0.0.17 的新核心承诺在**新的受支持
格式合同**内基本兑现，同时陌生格式仍是明显短板。v0.0.16 的 extended adapter
81/81 只是“按合同写满”的上界，v0.0.17 没有把它当成核心成绩。

## 7. 直接 Codex 对比

`comparison_subset.json` 是标签承载的两项目切片（`mat_battery_screening` 27 事件 +
`lingo_diachronic_drift` 14 事件 = 41 事件，受支持 27/陌生 14）。直接 Codex 对比
由独立子代理执行，遵守同一盲测顺序：先冻结 Codex 预测，再打开子集标签评分。
**直接 Codex 在这个小切片上明显优于 Roundweft 核心**，尤其是陌生格式：

| 系统 | 模式 | expected | predicted | matched | precision | recall | F1 | FP | missed |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Codex-direct | strict | 41 | 41 | 41 | 1.000000 | 1.000000 | 1.000000 | 0 | 0 |
| Codex-direct | lenient | 41 | 41 | 41 | 1.000000 | 1.000000 | 1.000000 | 0 | 0 |
| Roundweft-core（冻结切片） | strict | 41 | 28 | 28 | 1.000000 | 0.682927 | 0.811594 | 0 | 13 |
| Roundweft-core（冻结切片） | lenient | 41 | 28 | 28 | 1.000000 | 0.682927 | 0.811594 | 0 | 13 |

| 系统 | 范围 | 命中/期望 | recall | F1 |
|---|---|---:|---:|---:|
| Codex-direct | supported | 27/27 | 1.000000 | 1.000000 |
| Codex-direct | unfamiliar | 14/14 | 1.000000 | 1.000000 |
| Roundweft-core | supported | 26/27 | 0.962963 | 0.981132 |
| Roundweft-core | unfamiliar | 2/14 | 0.142857 | 0.250000 |

关键事实与限制：

- **运行。** Codex CLI `0.180.0`，模型 `gpt-6.3-astra`，reasoning effort `high`。
  成功运行于 2027-01-01 08:58:39Z–09:00:34Z（约 115 秒），输出 3,916 tokens，
  输入 276,587 tokens（238,588 cached）。第一次尝试因非交互审批策略被工具拒绝，
  未读到文件内容；唯一重试仅增加 `approval_policy="never"` 与
  `windows.sandbox="elevated"`（仍为 `read-only`），盲测输入、提示和模型未变。
- **冻结顺序。** 独立于主代理的子代理先准备仅含两项目快照、README §4–7 和
  taxonomy 的盲测工作区，运行 Codex 并把最终消息原样保存为 `direct-codex.json`
  （45 条：41 确定 + 4 `no_change` + 0 弃权），随后记录 blind-tree 哈希、冻结预测，
  再打开 `comparison_subset.json`。Roundweft 切片是主预测文件的确定性过滤：
  97 条 → 34 条（28 确定 + 5 `indeterminate` + 1 `no_change`），没有重跑或改规则。
- **Roundweft 的 13 个漏报**全部为 `omitted`，没有类型/目标错误或误报：12 个是
  陌生格式（R 模型/方法、YAML 数值、LaTeX↔YAML 关联），1 个是受支持的
  `result_superseded`（`results/legacy_screen.json` 的 `status` 标记）。
  Roundweft 切片弃权 5/34 = 0.147059；Codex 0/45。两系统各自控制轮 2/2 干净、
  基线轮无确定误报；Codex 的 4 个 `no_change` 覆盖 2 个控制轮与 2 个基线轮。
  这说明在受支持格式上 Roundweft 仍漏了 supersession，在陌生格式上则无法与直接
  推理竞争。
- **不是公平的能力上限比较。** 这是单模型、单次运行、两项目/15 轮/41 事实的小切片，
  每个格式轨道只有一个项目；Codex 额外获得任务提示、README 合同和通用推理/工具
  使用能力，而 Roundweft 是固定确定性管线；Codex 的 token/成本远高于本地核心。
  没有重复运行、种子或置信区间，因此 Codex 的 41/41 是切片特定的观测，不能推断其
  在完整 107 事件或真实公开项目上均满分；同样，Roundweft 的 0.8116 F1 也不能替代
  全语料 0.8632 F1。
- **来源与哈希。** 完整过程、提示、命令、13 个漏报记录与限制见本地证据
  `build/heldout-v017/codex-compare/README.md`（SHA-256
  `7d17012dcd8897032a598ebe23bb5592a9870bfb6507b86dfe8c8bff33fd7016`；
  不进入发布包）。`direct-codex.json` SHA-256
  `984691372ef416bc6e92410e0b63bdec880d3ff4a4b8cb600469d5a37d2929af`；
  `roundweft-subset.json` SHA-256
  `1b6483d1757b8bdb2a3e6e0b6495f4d52ce0223f387b4cd3c587dd537686fcc7`；
  子集报告 SHA-256
  `6b76dcba5ca5a3d2a946dbfeaa9ba70a63846e2ab1a9f89fa66e0d9885e99085`。
  因为子集 `expected` 不是完整 corpus freeze，评分使用 `--no-verify-freeze`，
  完整性靠来源哈希与 `subset_provenance.json` 记录。

## 8. 局限与复用纪律

1. **非双盲合同验收**：README 公开列出机制覆盖；实现方知道合同而不知道标签。
2. **规模小且合成**：6 个项目、107 个事件；不能替代真实公开项目的大规模验证。
3. **格式承诺边界**：YAML/XML 结果、LaTeX 表格、R 代码不在 v0.0.17 核心承诺内；
   它们的存在只通过文件删除/字节恢复等格式无关能力偶尔命中。总体 recall 0.7664
   仍主要被这 25 个陌生格式事件和 2 个受支持漏报拉低。
4. **`result_superseded` 尚未进入核心**：JSON `status` 显式标记尚未成为生命周期
   事件，当前结果为 0/1。
5. **TSV 行键映射缺陷**：评分结果中的 1 个 FP/1 个 target_error miss 来自适配器
   目标键映射；核心记录本身包含正确行键。为保持 one-shot 纪律未在 r1 上修补。
6. **原始生命周期可能同时保留历史候选与底层 `numeric_modified`**：本次评测适配器
   按 README 的字段转移优先级，对同一 `(path, field)` 用历史恢复替代重复的
   `numeric_modified`；首页摘要也做了去重。直接消费原始事件的下游需要采用同一
   优先级，或等待后续版本把该优先级前移到核心生命周期事件。
7. **未评分的输出**：叙事候选、首页摘要、协议参数新增/删除等不在本次 held-out
   事件分类中，只由单元/集成测试与合成 demo 验证。
8. **one-shot 纪律**：`heldout-v017-r1` 已消耗。任何规则修补都应在新的语料修订上
   验证，并同时报告旧版结果；不要对本报告中的 missed/false-positive 列表调参。
