---
name: methods-experiments-provenance
description: 方法与实验章节写作（证据账本 → 事实表 → 正文对齐 → 缺口追问）。当用户要求根据实验材料（配置文件、训练日志、启动脚本、代码、数据说明、实验记录、论文初稿）撰写、补写或修订论文的方法、实验设置、参数、数据集、对照实验、复现与限制条件章节，并要求“数值有出处、可复现、不编造”时使用。工作方式：脚本从材料抽取带文件行号的证据账本并发现取值冲突；模型只写事实表、缺口追问、要素覆盖自评和带引用标记的正文；脚本校验正文每个数字是否有来源、事实值是否与证据一致、冲突是否已追问，输出成稿、参数表、事实—来源映射、追问清单、修改记录和 result.json。不适用于：纯语言润色、文献综述、与实验材料无关的写作、只做内容问答。
---

# 方法与实验章节：每个数字都有出处，每个缺口都有人被追问

本 Skill 解决一个具体问题：**方法与实验章节里的参数取值、数据集版本与划分、训练与评测条件，是否与配置文件、日志、代码一致，并且能被第三方逐条核对。**

做法是把“读材料”和“写正文”分开，中间放一层可校验的**事实表**：

1. **脚本抽证据**：从配置、日志、脚本、代码、CSV、说明文档中抽出 `键 = 值（文件:行号）`，自动发现同一参数在不同材料里取值不一致的地方。
2. **模型写事实与正文**：模型不抄材料里的数字，而是写事实表（每条事实挂到证据编号上），再写正文；正文里每个数字后面跟一个事实标记。
3. **脚本对齐校验**：正文里没有来源的数字、与证据对不上的事实值、没追问的冲突、没评估的要素，全部报出来，修完才算完成。

脚本只依赖 Python 3.8+ 标准库。`SKILL_DIR` 为本文件所在目录（评测环境为 `/skills/weekly-skill`）。

## 0. 先判断是否适用

| 输入情况 | 处理 |
|-|-|
| 要求写/补/改方法、实验、设置、参数、数据集、对照、复现或限制章节，且给了实验材料或其路径 | 执行本流程 |
| 只问内容、只要润色、没有实验材料也没有数值 | **不使用**本流程 |
| 材料缺失或全部无法读取 | 仍执行第 1 步，结果 `status=failed`，在 `gaps` 写明缺什么；不编造任何数值 |
| 材料是 PDF / Office / 图片 | 先用环境内工具提取为文本放入 `work/extracted/`（见 `references/evidence-guide.md`），再重跑第 1 步 |

## 1. 读取案例并建立证据账本（1 次调用）

```bash
python3 "$SKILL_DIR/scripts/prepare_case.py" --input-dir /input --work-dir /app/work --out-dir /app/output
```

- 自动定位 `/input/case.json` 与 `task.md`，列出 `output_contract` 的字段名（兼容字符串列表、对象列表、`{"fields":[...]}` 三种写法），逐个文件判断角色（config / log / code / script / table / data_doc / draft / binary）。
- 生成 `work/evidence.json`（全部证据）、`work/evidence_index.md`（按文件分组的紧凑索引，`E001  L12  key = value unit`）、`work/conflicts.json`（同键异值，分 high / info）、`work/inventory.md`、`work/case_summary.json`。
- 立刻写出一份诚实的 `/app/output/result.json`（`status=partial`，`stage=prepared`），保证任何时刻 `/app/output` 都有可核验的东西。
- 读完打印的简报后再决定读哪些原文：**先读 `task.md` 全文和 `evidence_index.md`**，只对需要写“步骤、预处理、流程”这类非数值内容的材料去读原文片段。不要把所有材料整篇打印。

## 2. 写事实表 `work/facts.json`（1–2 次调用）

一条事实 = 一个要写进正文的数值或论断。**数值只能来自证据编号，不得凭记忆或常识填写。**

```json
{"facts": [
  {"id": "F001", "element": "parameters", "name": "初始学习率", "value": "0.1", "unit": "", "applies_to": "SGD",
   "source_type": "config", "evidence": ["E017", "E057"], "in_table": true},
  {"id": "F002", "element": "settings", "name": "GPU", "value": "RTX 3090", "unit": "", "applies_to": "全部实验",
   "source_type": "log", "evidence": ["E062"]},
  {"id": "F003", "element": "results", "name": "测试准确率", "value": "92.5 ± 0.3", "unit": "%", "applies_to": "3 次重复",
   "source_type": "log", "evidence": ["E082", "E083", "E084"]},
  {"id": "F004", "element": "settings", "name": "预处理说明", "value": "", "source_type": "data_doc",
   "evidence": ["E007"], "text": "训练时随机裁剪与水平翻转，测试时仅归一化"},
  {"id": "F005", "element": "datasets", "name": "数据集版本", "value": "v2.1", "source_type": "author_confirm",
   "evidence": [], "note": "材料未写明版本，按作者口头说明填写，需确认"}
]}
```

- `element` 取：`steps`（方法步骤）`settings`（实验设置）`parameters`（参数）`datasets`（数据集与划分）`baselines`（对照实验）`repro_limits`（复现与限制）`results` `other`。
- `source_type` 取：`config` `log` `code` `script` `env` `data_doc` `table` `draft` `task`（材料类，**必须**给 `evidence`）；`author_confirm`（作者确认但材料未记录）、`assumption`（不得不采用的假设）、`material_gap`（材料没有，应写入 gaps）。
- 事实的 `value` 中出现的每个数字，必须能在所引证据的原文中找到（脚本逐个核对）。均值±标准差写成 `"92.5 ± 0.3"`，重复次数一并写入 `value`（如 `"92.5 ± 0.3 (3 runs)"`）。
- 参数、设置、数据集、对照类的事实默认进入参数表（`in_table` 默认 true）；只在正文里出现的流程说明设 `in_table: false` 或不写数值。
- 多条证据指向同一事实时全部列出；证据之间有冲突时，用 `note` 写明你采用了哪个、为什么，并在第 3 步为它写一条追问。

## 3. 写缺口与覆盖自评（与第 2 步合并为 1 次调用）

**`work/gaps.json`**：材料不足、互相矛盾、版本不明、无法判断的每一处，都写成一条**给作者的具体问题**。问题要能直接回答（是/否或填一个值），并说明不确认会坏在哪。

```json
{"gaps": [
  {"id": "G001", "element": "parameters", "kind": "conflict", "evidence": ["E052", "E058"],
   "question": "训练实际使用的批量大小是 128 还是 64？config.yaml.txt 与日志为 128，run.sh.txt 写的是 64，脚本是否已过期？",
   "impact": "批量大小影响学习率与训练时间的可复现性，写错会让读者得到不同的训练曲线。"}
]}
```

- `kind` 取：`missing`（材料没有）`conflict`（材料之间不一致）`unclear`（表述含糊）`unverifiable`（无法核对）。
- `conflicts.json` 中每条 `high` 冲突必须至少被一条 gap 引用（`evidence` 里含该冲突的证据编号），否则校验报 `unaddressed_conflict`。`info` 级（同一日志内随训练变化的 loss/acc 等）不需要处理。
- 追问清单的写法与常见缺口类型见 `references/checklist-and-questions.md`。

**`work/coverage.json`**：对题目要求的六类要素逐项自评，不许漏项。

```json
{"coverage": [
  {"element": "settings", "status": "covered", "sections": ["4.3 实验设置"], "note": "硬件、版本、种子均来自日志", "gap_ids": []},
  {"element": "baselines", "status": "gap", "sections": [], "note": "材料中没有基线信息", "gap_ids": ["G002"]}
]}
```

- `status`：`covered`（正文中至少引用了一条该要素的事实）/ `partial`（写了一部分，其余在 gap 里）/ `gap`（材料没有，已追问）。标 `covered` 却没有引用该要素的事实会报 `HIGH`；标 `partial` 必须挂 gap。
- `sections` 填草稿中真实存在的小节标题；`gap_ids` 把缺口挂到要素上。
- 任务只要求写部分章节时，其余要素仍要自评：材料里有就标 `covered/partial` 并写进去，材料没有就标 `gap` 并追问“是否需要补写”。要素明显不在任务范围内时标 `gap`，在 `note` 写明“任务未要求”。

## 4. 写正文 `work/draft.md`（1–3 次调用）

普通 Markdown。每个数值后面紧跟该事实的标记 `{{F001}}`；需要作者确认的地方跟缺口标记 `{{G001}}`；不是事实值的数字（图号、章节号、公式号）用 `{{X:<原因>}}` 豁免。同一句里有多个数字时，把所用到的事实标记都放在该句内。

```markdown
## 4.3 实验设置

全部实验在单块 NVIDIA GeForce RTX 3090{{F002}} 上完成。训练使用配置文件中的参数，单个 epoch 耗时约 181 s{{F010}}。
批量大小在材料中不一致：配置与日志为 128{{F001}}，启动脚本为 64{{F030}}，本文暂按配置取值，待作者确认{{G001}}。
```

- 校验按**句**进行：一句话里出现的每个数字，必须被同一句中某个 `{{F###}}` 所指事实的 `value` 覆盖；否则报 `unsourced_number`。`CIFAR-10`、`ResNet-50`、`FP16`、`RTX 3090` 这类标识符不算数值（但 `3090` 这类硬件型号会算，请照常挂事实）。
- 小节标题、参考文献、代码块不校验；表格行按行校验。
- 缺口必须在正文对应位置用 `{{G###}}` 标出：正式稿中它会保留为“〔待确认 G001〕”，未确认的内容不得悄悄写成确定语句。
- 各要素的写法（步骤怎么拆、训练/验证/测试怎么分开、限制条件怎么落到失效场景）见 `references/writing-rules.md`。
- 修订任务：保留原稿中仍然正确的句子，改正与材料不符的数值并挂上事实标记；原稿中材料无法支持的数字，改为缺口标记。修改记录由脚本对比原稿自动生成。

## 5. 校验并生成全部产物（1 次调用）

```bash
python3 "$SKILL_DIR/scripts/build_result.py" --input-dir /input --work-dir /app/work --out-dir /app/output \
  [--base-draft /input/<被修订的原稿.md>] [--format md|docx|tex]
```

- 未给 `--base-draft` 时脚本会尝试 `case.json` 的 `draft` / `base_draft` / `source_file` 字段。
- 任务要求 Word / LaTeX 而未指定时，脚本从 `task.md` 与 `case.json` 的文字判断；判断不了就用 `--format` 明确传入。
- 产物：`chapter.md`（正式稿）、`chapter_annotated.md`（事实→证据标注版）、`param_table.md/.csv`、`fact_source_map.json`、`coverage_report.json`、`gaps_and_questions.md`、`change_log.md/.json`、`changes.diff`、`chapter.docx`（python-docx 可用时）及其 PDF/PNG 预览（LibreOffice 可用时）、`alignment_report.json`、`result.json`。

**先落盘再完善**：第一次跑完就已经有一份完整的 `/app/output`。按打印的 `[HIGH]` 列表回到第 2–4 步修正，再跑本命令，直到没有 `HIGH` 且契约字段全部填上，或预算用尽（最多再跑 2 轮）。

## 6. result.json 与状态规则（由脚本生成，勿手改）

`result.json` 顶层含：`case_id`、`status`、`main_result`、`chapter`、`sources`（事实→文件:行号）、`params`、`coverage`、`alignment`（全部校验明细）、`conflicts`、`human_confirm_items`、`gaps`、`questions`、`changes`、`uncertainty`、`anomalies`、`outputs`（每个产物的 sha256），以及 **`output_contract` 的每个字段**（字段名原样出现在顶层）。

- 契约字段按名称和别名自动映射（`chapter/draft/manuscript→正文`、`source_map/provenance/evidence→来源映射`、`to_confirm/clarifications→待确认`、`diff/edits→修改记录` 等）。打印 `UNFILLED contract fields` 时，把对应内容写进 `work/extra_fields.json`（键 = 字段名）后重跑。
- `status`：`success` = 正文已生成、无 `HIGH` 校验项、契约字段全部填上、六类要素均已自评（**声明过的缺口不算失败**）；`partial` = 正文存在但有未解决的 `HIGH`、有要素未评估或契约字段未填；`failed` = 没有正文。
- 已声明的缺口、待确认项、要素未覆盖情况都会写入 `uncertainty` / `gaps` / `human_confirm_items`，partial 必须能从中看出边界。

## 7. 异常处理

| 情况 | 处置 |
|-|-|
| `case.json` 缺失或 `output_contract` 为空 | 继续，按本文件默认结构输出；在 `uncertainty` 注明“未声明输出契约” |
| 材料是 PDF / docx / 图片 | 用环境内工具（pdf-text-tool、ocr-tool、pandoc、python-docx）提取为文本存入 `work/extracted/<原名>.md`，重跑第 1 步；提取失败写入 `anomalies`，只处理能可靠读取的材料 |
| 材料过大（日志数十万行） | 第 1 步每个文件最多保留 320 条证据（首 260 + 末 40）；需要更多时按文件名读原文片段，并在 `uncertainty` 注明证据被截断 |
| 同一参数多个取值（配置 vs 脚本 vs 日志） | 不自行裁决：优先级仅供参考（日志记录的实际运行参数 > 启动脚本 > 配置文件），正文挂事实标记 + 缺口标记，并写追问 |
| 某个数值材料里完全没有 | 不得用“常用值”填补。写进 `gaps`，正文用 `{{G###}}` 占位；确需成稿时可用 `source_type: assumption` 并注明“假设，待确认” |
| 数据集版本不明 | 不得猜版本号；在事实表用 `author_confirm` 或写入 gap，追问具体版本/下载日期/校验和 |
| 脚本报错 | 保留已生成产物；在 `work/extra_fields.json` 之外另建 `work/run_notes.md` 记录错误原文，`result.json` 的 `anomalies` 会带出 `case_summary.json` 中的说明；状态 partial/failed |
| 脚本无法运行（缺 Python 等） | 手写最小 `result.json`：`case_id`、`status: "partial"`、`stage: "handwritten"`、契约字段、`chapter`（正文全文）、`gaps`、`uncertainty: ["脚本未运行，数值未经过自动对齐校验"]` |
| 重复运行 | 不依赖记忆；每次以 `evidence.json` 的编号为准，所有结论可由脚本重算 |

## 8. 自查与限制

```bash
python3 "$SKILL_DIR/tests/run_example.py"      # 端到端示例：正常路径 success，注入 4 类错误后均被拦下
```

- 适用：中、英文方法与实验章节的新写、补写与修订；输入为文本类实验材料，PDF/Office 需先提取。
- 不做：事实核查（只核对“与材料是否一致”，不判断材料本身对错）、补造材料外数据、代替作者裁决冲突。
- 预算：每案例约 8–12 次请求（第 1 步 1 次、第 2–3 步 1–2 次、第 4 步 1–3 次、第 5 步 1 次、修正 1–3 次）。
- 维护：同义词与键名归一化在 `scripts/extract_evidence.py` 顶部（`SYNONYMS`、`TIME_VARYING`），新增学科术语时同步补充；追问模板在 `references/checklist-and-questions.md`。
