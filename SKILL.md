---
name: methods-experiments-provenance
description: 方法与实验章节写作（证据账本 → 事实表 → 正文逐句对齐 → 缺口追问）。当用户要求根据实验材料（配置文件、训练日志、启动脚本、代码、数据说明、实验记录、论文初稿，含 PDF/Word/PPT/Excel）撰写、补写或修订论文的方法、实验设置、参数、数据集、对照实验、结果、复现与限制条件章节，并要求“数值有出处、可复现、不编造”时使用。工作方式：脚本从材料抽取带文件行号的证据账本并发现取值冲突；模型只写一个 authoring.md（事实表、缺口追问、要素自评、带引用标记的正文）；脚本逐句校验正文数字是否有来源、事实值是否与证据一致、冲突是否已追问，输出成稿、参数表、事实—来源映射、追问清单、修改记录和 result.json。不适用于：纯语言润色、文献综述、与实验材料无关的写作、只做内容问答。
---

# 方法与实验章节：每个数字都有出处，每个缺口都有人被追问

本 Skill 解决一个具体问题：**章节里的参数取值、数据集版本与划分、训练与评测条件，是否与配置文件、日志、代码一致，并且能被第三方逐条核对。**

| 角色 | 做什么 |
|-|-|
| 脚本 | 从材料抽出 `键 = 值（文件:行号）` 的证据账本，发现同键异值；逐句校验正文；生成全部产物 |
| 模型 | **只写一个文件** `work/authoring.md`：事实表（挂证据编号）+ 缺口追问 + 要素自评 + 带标记的正文 |

脚本只依赖 Python 3.8+ 标准库（有 Pillow / python-docx / LibreOffice 时功能更多）。`SKILL_DIR` 为本文件所在目录（评测环境为 `/skills/weekly-skill`）。正文语言与任务要求一致（中文任务写中文，英文任务写英文）。

## 时间与调用预算

每个案例的硬预算是 **900 秒 / 64 次请求**。目标 **6–8 次请求**完成：

| 步 | 动作 | 请求 |
|-|-|-|
| 1 | 运行 `prepare_case.py`（建账本 + 脚本自动成稿落盘） | 1 |
| 2 | 读 `task.md` 和 `evidence_index.md` | 1–2 |
| 3 | 写 `work/authoring.md`（一次写完整） | 1 |
| 4 | 运行 `build_result.py` | 1 |
| 5 | 按打印的 `[HIGH]` 修改 `authoring.md`，重跑第 4 步 | 1–2 |

硬性止损：**第 4 步最多跑 3 轮**；剩余时间不足 25% 时停止修改，以现有产物收尾（任何时刻 `/app/output` 都是完整的）。不要整篇打印材料，不要把 `evidence.json` 全部读入。

## 0. 是否适用

| 输入情况 | 处理 |
|-|-|
| 要求写/补/改方法、实验、设置、参数、数据集、对照、结果、复现或限制章节，且给了实验材料 | 执行本流程 |
| 只问内容、只要润色、没有实验材料也没有数值 | **不使用**本流程 |
| 材料是 PDF / Word / PPT / Excel | 第 1 步自动提取；提取失败（扫描件、无文本层）时调用环境内的 PDF/OCR 工具，把文本存为 `/app/work/extracted/<原名>.md`，重跑第 1 步 |
| 材料缺失或全部无法读取 | 仍执行第 1 步，`status=failed`，缺口里写明缺什么；**不编造任何数值** |

## 1. 建账本并先落盘（1 次调用）

```bash
python3 "$SKILL_DIR/scripts/prepare_case.py" --input-dir /input --work-dir /app/work --out-dir /app/output
```

一条命令完成：定位 `/input/case.json` 与 `task.md`、读取 `output_contract` 字段名、PDF/Office 转文本、抽取证据账本、发现冲突，并**立刻用脚本生成一版完整的 `/app/output`**（成稿、参数表、来源映射、追问清单、`result.json`、Word 与预览）。

打印的简报里有四样要看的：`output_contract fields`（契约字段名）、`conflicts`（同键异值，`high` 必须追问）、`extract:`（哪些文件没能提取）、`== FIRST VERSION ==` 后的 `[HIGH]` 列表（脚本自评，告诉你哪里最该动手）。

产物：`work/evidence_index.md`（紧凑索引：`E012 L34 learning_rate = 2e-5`）、`work/evidence.json`（全部证据，按需查）、`work/conflicts.json`、`work/inventory.md`、`work/facts_auto.json`、`work/gaps_auto.json`（脚本自动生成的事实与追问，可参考也可改写）。

## 2. 读材料（1–2 次调用）

1. 读 `task.md` 全文：要写哪些章节、给谁看、要求什么格式。
2. 读 `work/evidence_index.md` 的**前 200 行左右**；材料多时只追读与题目相关的文件分组。
3. 只有写“方法步骤、预处理、流程”这类非数值内容时，才去读对应材料的原文片段。

## 3. 写 `work/authoring.md`（1 次调用，一次写完整）

一个文件、五个段，标题固定为 `## facts` `## gaps` `## coverage` `## extra` `## draft`。前四段各放一个 JSON 代码块。完整示例见 `examples/model_output/authoring.md`。

````markdown
## facts
```json
[["parameters", "learning rate", "2e-5", "", "all runs", "config", ["E012"], ""],
 ["settings",   "GPU", "1x A100 80GB", "", "all runs", "env", ["E002"], ""]]
```

## gaps
```json
[{"id": "G001", "element": "parameters", "kind": "conflict", "evidence": ["E018", "E010"],
  "question": "训练实际生效的随机种子是配置文件的 1234 还是启动脚本传入的 42？",
  "impact": "种子决定初始化与数据顺序，写错则重跑得不到相同结果。"}]
```

## coverage
```json
[{"element": "parameters", "status": "partial", "sections": ["参数"], "note": "种子未定", "gap_ids": ["G001"]}]
```

## extra
```json
{"status": "partial"}
```

## draft
（正文，普通 Markdown，见下方标记规则）
````

**facts**：每行一条，紧凑数组 `[element, name, value, unit, applies_to, source_type, evidence, note]`。

- `element`：`steps`（方法步骤）`settings`（实验设置）`parameters`（参数）`datasets`（数据集与划分）`baselines`（对照实验）`repro_limits`（复现与限制）`results` `other`。
- `value` 里的每个数字必须能在所引证据原文中找到（脚本逐个核对）。均值±标准差写成 `"92.5 ± 0.3 (3 runs)"`。
- `source_type`：`config` `log` `code` `script` `env` `data_doc` `table` `draft` `task`（材料类，必须给 `evidence`）；`author_confirm`（作者确认过但材料未记录）、`assumption`（假设）——后两类必须在 `note` 写明待确认什么。不写 `source_type` 时脚本按所引证据自动判定。
- 编号 `F001…` 由脚本按行序分配；事实多时（30 条以上）优先保留会写进正文的。

**gaps**：材料不足、互相矛盾、版本不明、无法核对的每一处，写一条**能直接回答**的问题 + 不确认会坏在哪。`kind`：`missing` `conflict` `unclear` `unverifiable`。脚本会自动补上遗漏的高优先级冲突和缺失的代码版本/依赖清单/启动命令/基线，你只需写脚本不知道的（题目特有、材料细节）。

**coverage**：六类要素逐项自评，不许漏项。`status`：`covered`（正文中至少引用了一条该要素的事实）/ `partial`（写了一部分，必须挂 gap）/ `gap`（材料没有，已追问；不在任务范围内时在 `note` 写“任务未要求”）。`sections` 填正文中真实存在的小节标题。

**extra**：`build_result.py` 打印 `UNFILLED contract fields` 时，把那些字段写在这里（键 = 字段名）。通常留空对象 `{}`。

**draft**：普通 Markdown 正文，数值必须带标记。

- 数值后紧跟事实标记 `{{F001}}`；需作者确认处跟缺口标记 `{{G001}}`；不是事实值的数字（章节号、图号、公式号、单位名）用 `{{X:<原因>}}` 豁免。
- **校验按句进行**：一句话（或表格一行）里出现的每个数字，必须被**同一句**内某个 `{{F###}}` 所指事实的 `value` 覆盖。一句里有多个数值时，把所有事实标记都放在这一句末尾。`CIFAR-10`、`ResNet-50` 这类标识符不算数值。
- 缺口必须在正文对应位置用 `{{G###}}` 标出：成稿中保留为“〔待确认 G001〕”，不得悄悄写成确定语句。
- 同一参数多个取值时不自行裁决：把各值和来源都写出来，挂事实标记 + 缺口标记。
- 写作要点（步骤怎么拆、训练/验证/测试怎么分、限制条件怎么落到失效场景）见 `references/writing-rules.md`，时间允许时读一遍。
- 修订任务：保留原稿中仍正确的句子，改正与材料不符的数值并挂标记；原稿中材料无法支持的数字改为缺口标记。

## 4. 校验并生成全部产物（1 次调用）

```bash
python3 "$SKILL_DIR/scripts/build_result.py" --input-dir /input --work-dir /app/work --out-dir /app/output \
  [--base-draft /input/<被修订的原稿.md>] [--format md|docx|tex]
```

- `--format` 不给时，脚本从 `task.md` / `case.json` 的文字判断（要求 Word 就出 docx，要求 LaTeX 就出 tex，否则 md）。
- 产物：`chapter.md`、`chapter_annotated.md`（事实→证据标注版）、`param_table.md/.csv`、`fact_source_map.json`、`coverage_report.json`、`gaps_and_questions.md`、`change_log.md/.json` + `changes.diff`（修订任务）、`chapter.docx` + `chapter_preview_p*.png`、`alignment_report.json`、`result.json`。
- 打印的每条 `[HIGH]` 都给出了行号和修法。常见修法：`unsourced_number` → 在该句补 `{{F###}}` 或 `{{X:原因}}`；`fact_value_not_in_evidence` → 核对证据编号并改正取值；`unaddressed_conflict` → 在 gaps 里为该冲突写一条追问并在正文挂 `{{G###}}`；`element_covered_but_no_sourced_facts` → 该句引用该要素的事实，或把状态改成 `partial/gap` 并挂 gap。
- 改 `authoring.md` 后直接重跑本命令（派生文件会自动刷新）。模型没写或没写全的部分，脚本用证据账本补齐：缺事实表→自动生成；缺正文→自动成稿；缺参数表或冲突段落→追加；缺自评→按引用事实自动评估。这些都在 `result.json` 的 `auto_assembled` 与 `uncertainty` 中如实标注。

## 5. result.json 与状态（脚本生成，勿手改）

顶层含 `case_id`、`status`、`main_result`、`chapter`、`sources`、`params`、`coverage`、`alignment`、`conflicts`、`gaps`、`questions`、`human_confirm_items`、`changes`、`uncertainty`、`anomalies`、`outputs`（每个产物的 sha256），以及 **`output_contract` 的每个字段**（原样出现在顶层，正文类字段填正文全文，路径类字段填文件名）。

`status`：`success` = 有正文、无 `HIGH`、契约字段全填、六类要素均已自评（**声明过的缺口不算失败**）；`partial` = 有正文但有未解决的 `HIGH` / 要素未评估 / 契约字段未填；`failed` = 没有正文。已声明的缺口和待确认项写入 `uncertainty` / `gaps` / `human_confirm_items`。

## 6. 异常处理

| 情况 | 处置 |
|-|-|
| `case.json` 缺失或 `output_contract` 为空 | 继续，按默认结构输出；`uncertainty` 注明“未声明输出契约” |
| PDF / Office 提取失败（扫描件、图片） | 用环境内 PDF/OCR 工具提取，存为 `/app/work/extracted/<原名>.md`，重跑第 1 步；仍失败则写入 `uncertainty`，只处理能可靠读取的材料 |
| 日志数十万行 | 每个文件最多保留 320 条证据（首 260 + 末 40）；需要更多时按文件名读原文片段 |
| 某个数值材料里完全没有 | 不得用“常用值”填补。写进 gaps，正文用 `{{G###}}` 占位 |
| Word 需要预览但没有 LibreOffice | 脚本已用 Pillow 渲染正文内容预览；环境有 office 渲染工具时可另存 `chapter_preview_*.png` 覆盖 |
| 脚本报错 | 保留已生成产物，在 `work/run_notes.md` 记录错误原文；状态 partial/failed |
| 脚本无法运行（缺 Python） | 手写最小 `result.json`：`case_id`、`status: "partial"`、`stage: "handwritten"`、契约字段、`chapter`（正文全文）、`gaps`、`uncertainty: ["脚本未运行，数值未经过自动对齐校验"]` |

## 7. 自查与限制

```bash
python3 "$SKILL_DIR/tests/run_example.py"      # 端到端：正常路径 success，注入错误后均被拦下
```

- 适用：中、英文方法与实验章节的新写、补写与修订；文本、PDF、Office 材料均可。
- 不做：事实核查（只核对“与材料是否一致”，不判断材料本身对错）、补造材料外数据、代替作者裁决冲突。
- 维护：键名归一化在 `scripts/extract_evidence.py` 顶部（`SYNONYMS`、`TIME_VARYING`）；追问模板在 `references/checklist-and-questions.md`；证据读法在 `references/evidence-guide.md`。
