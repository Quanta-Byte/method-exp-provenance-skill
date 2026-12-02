# methods-experiments-provenance — 方法与实验章节写作 Skill（证据账本 · 事实表 · 正文对齐 · 缺口追问）

> 本目录即提交物。`SKILL.md` 是 Agent 读的入口；`scripts/` 是实际运行的脚本；`references/` 是规则；`examples/` 与 `tests/` 是最小示例与自查。
> 示例中的输入与输出均为**示意**，用于说明接口和流程，不是正式测试案例，也不是评测答案。

## 1. 解决的问题

方法与实验章节最常见的失败不是句子不通，而是**数字没有出处**：初稿写 dropout 0.5，代码默认是 0.0；配置里批大小 128，启动脚本写 64；数据集只写名字不写版本；训练和测试的预处理混在一句话里。读者读得通，却复现不出来，也无从核对。

本 Skill 把“读材料”和“写正文”分开，中间放一层可校验的**事实表**：

1. **脚本抽证据**（`extract_evidence.py`）：从配置、日志、脚本、代码、CSV、说明文档中抽出 `键 = 值（文件:行号）`，把 `data.batch_size`、`--batch-size`、`batch_size=` 归一化成同一个键，自动发现同键异值的冲突。
2. **模型只写四样东西**：事实表 `facts.json`（每条事实挂证据编号）、缺口追问 `gaps.json`、六类要素覆盖自评 `coverage.json`、带引用标记的正文 `draft.md`（`{{F001}}` 引用事实、`{{G001}}` 标注缺口）。
3. **脚本对齐校验**（`build_result.py`）：逐句检查正文里每个数字是否被同一句中的事实覆盖；事实值是否真的出现在所引证据里；引用的证据编号是否存在；`high` 级冲突是否已有人被追问；六类要素是否都已自评。任何一项不过，`status` 不能是 `success`。
4. **脚本生成全部产物**：正式稿（自动去掉标记，未确认处保留“〔待确认 G001〕”）、标注版、参数表、事实—来源映射、追问清单、修改记录（对比原稿自动生成）、`result.json`。

因为成稿是由“事实表 + 带标记草稿”推导出来的，**正文里每一处数值都能回溯到文件行号，每一处缺口都对应一个给作者的具体问题**。

与“填空式章节模板”的区别：模板只保证结构齐全；这里结构齐全由 `coverage.json` 逐项自评保证，数值正确由证据对齐保证，缺口由追问清单保证，三者都由脚本而不是模型自述来判定。

## 2. 环境与安装

- Python 3.8+，脚本只依赖标准库，无需安装任何包。
- 可选：`python-docx`（生成 `.docx`）、LibreOffice（渲染 PDF/PNG 预览）、`pandoc`（生成 `.tex`）、PyMuPDF（PDF 转 PNG）。缺少时脚本不报错，只在 `result.json` 的 `anomalies` 中如实说明未生成对应产物。
- 评测环境会把本目录安装到 `/skills/weekly-skill`；本地使用时 `SKILL_DIR` 指向本目录。

```
SKILL_DIR/
├── SKILL.md                          入口：触发边界、5 步流程、标记语法、异常处理
├── README.md                         本文件
├── scripts/
│   ├── skilllib.py                   公共函数（IO、契约字段归一化、分句、数字识别与掩码）
│   ├── prepare_case.py               第 1 步：读案例、盘点材料、写早期 result.json、抽证据
│   ├── extract_evidence.py           证据账本：配置/日志/脚本/代码/CSV/JSON/中英文说明的抽取与冲突检测
│   └── build_result.py               第 2 步：事实校验、正文对齐、冲突处置、生成全部产物与 result.json
├── references/
│   ├── writing-rules.md              六类要素各自要写到什么程度（含反例与改写标准）
│   ├── checklist-and-questions.md    自查清单、按缺口类型的追问模板（中英）、常见失败模式
│   └── evidence-guide.md             证据账本的抽取范围、键名归一化、已知边界、PDF/Office 处理
├── examples/
│   ├── case/                         示意输入：case.json、task.md 与 7 份材料（含一处配置与脚本的冲突）
│   ├── model_output/                 示意：模型应写出的 4 个文件
│   ├── expected_output/              示意：脚本生成的成稿、参数表、追问清单、修改记录
│   └── README.md                      示例说明与复现命令
└── tests/
    ├── run_example.py                 端到端自查（42 项）
    └── last_run.txt                   最近一次自查的完整输出
```

## 3. 调用步骤

```bash
SKILL_DIR=/skills/weekly-skill            # 本地使用时改为本目录
python3 "$SKILL_DIR/scripts/prepare_case.py" --input-dir /input --work-dir /app/work --out-dir /app/output

# （模型）读 task.md 与 work/evidence_index.md，写：
#   /app/work/facts.json      事实表（数值挂证据编号）
#   /app/work/gaps.json       缺口与追问
#   /app/work/coverage.json   六类要素覆盖自评
#   /app/work/draft.md        带标记的正文

python3 "$SKILL_DIR/scripts/build_result.py" --input-dir /input --work-dir /app/work --out-dir /app/output \
        [--base-draft /input/<被修订的原稿>] [--format md|docx|tex]
# 按 [HIGH] 列表修正后重跑，直到无 HIGH 且契约字段全部填上
```

四个模型文件的字段、标记语法与状态规则见 `SKILL.md` 第 2–6 节。

## 4. 输入与输出

**输入**：`/input/case.json`（`output_contract` 支持字符串列表、对象列表、`{"fields":[...]}`、字段规格字典四种写法）、`task.md`、以及任意文本类实验材料。PDF / Word / 图片先用环境内工具提取为 `work/extracted/*.md`，再重跑第 1 步即可并入账本。

**输出**（`/app/output`）：

| 文件 | 内容 |
|-|-|
| `chapter.md` / `chapter.docx` | 正式稿（可编辑），未确认处保留“〔待确认 G###〕” |
| `chapter_annotated.md` | 标注版：`[F008←E015,E060]`，事实直接对应证据编号 |
| `param_table.md` / `.csv` | 参数表：名称、取值、单位、作用对象、来源类型、来源定位（文件:行号）、事实编号 |
| `fact_source_map.json` | 全部事实到证据的映射（含原文片段与正文行号） |
| `gaps_and_questions.md` | 追问清单（问题 + 不确认的影响 + 依据）与证据冲突列表 |
| `coverage_report.json` | 六类要素覆盖情况 |
| `change_log.md` / `.json`、`changes.diff` | 对原稿的段落级修改记录（有原稿时） |
| `alignment_report.json` | 全部校验明细（high / medium / low） |
| `result.json` | 输入标识、状态、主结果、来源映射、缺口、待确认项、不确定性、异常、产物哈希，以及 `output_contract` 的每个字段 |
| `chapter_preview_p*.png` | 预览（仅当环境里有 LibreOffice 时生成，否则在 `anomalies` 说明） |

**状态规则**：`success` = 正文已生成、无 `HIGH` 校验项、契约字段全部填上、六类要素均已自评（**声明过的缺口不算失败**）；`partial` = 有未解决的 `HIGH`、要素未评估或契约字段未填；`failed` = 没有正文。第 1 步跑完就会写出一份 `status=partial` 的诚实结果，之后逐步完善。

## 5. 关键方法

- **证据账本与键名归一化**：`SYNONYMS` 把 `lr / lrate / base_lr / learning_rate` 归为一个键，`data.` / `train_` 前缀会被去掉，配置、脚本、日志、代码里的同一个参数因此能相互比对。
- **冲突分级**：静态量（批大小、种子、轮数、版本、数据集名……）不一致判 `high`，必须追问或在事实表里 `resolves_conflict` 并说明取舍；单文件内随训练变化的 loss/acc 判 `info`。
- **句级数值校验**：正文按句切分，一句话里的每个数字必须被同一句中某个 `{{F###}}` 所指事实的值覆盖。`CIFAR-10`、`ResNet-50`、`FP16`、DOI、哈希、日期、图号/表号/章节号会被识别为标识符而不计为数值（或可用 `{{X:<原因>}}` 豁免）。
- **事实—证据一致性**：事实值里的每个数字必须能在所引证据的原文中找到，模型把 0.1 写成 1.0 会被直接拦下。
- **表格与正文同源**：参数表由事实表生成，正文和表格引用的是同一批事实，不会各说各话；脚本还提示“表里有但正文没提”“正文有但表里没有”的参数。
- **缺口必须可回答**：每条缺口要有具体问题和“不确认的影响”；`high` 冲突未被任何缺口引用时报 `unaddressed_conflict`。

## 6. 适用场景与限制

- 适用：中、英文方法与实验章节的新写、补写、修订；输入为配置、日志、脚本、代码、CSV、数据说明、实验记录、初稿等文本类材料。
- 不做：判断材料本身对错（只核对正文与材料是否一致）、补造材料外数据、代替作者裁决冲突、语言润色。
- 中文材料：数字与“学习率为 0.1”这类键值可自动抽取，但覆盖面弱于英文配置/日志；以中文为主的案例需要多读原文，并在 `uncertainty` 注明。
- 证据抽取是启发式的，会有少量噪音键，不会漏掉配置文件里的标量；每文件最多 320 条证据，超长日志的中段不入账本。

## 7. 自查

```bash
python3 "$SKILL_DIR/tests/run_example.py"
```

对示意案例跑完整流程：正常路径应得 `success`；随后注入 4 类错误（引用不存在的证据、事实值与证据不符、正文无来源数字、删除缺口与覆盖自评），确认每类都被拦下并把状态降为 `partial`；空工作目录与输入目录缺失时应报 `failed` 而不崩溃。另含回归项：启动脚本 `--seed 42` 与配置 `seed = 1234` 的冲突、单行 JSON 的行号、日志里回显的命令行、PDF 等容器文件不当作文本、中英文待确认标记。最近一次结果（49 项）见 `tests/last_run.txt`。

## 8. 维护

- 同义词与键名归一化：`scripts/extract_evidence.py` 顶部 `SYNONYMS` / `CANON`；新增学科术语时同步补充。
- 判定为“随训练变化”的键：同文件 `TIME_VARYING`。
- 写作规则与追问模板：`references/writing-rules.md`、`references/checklist-and-questions.md`。
- 版本：`scripts/skilllib.py` 中 `SKILL_VERSION`。
