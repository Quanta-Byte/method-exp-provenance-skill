# methods-experiments-provenance — 方法与实验章节写作 Skill（证据账本 · 事实表 · 正文对齐 · 缺口追问）

> 本目录即提交物。`SKILL.md` 是 Agent 读的入口；`scripts/` 是实际运行的脚本；`references/` 是规则；`examples/` 与 `tests/` 是最小示例与自查。
> 示例中的输入与输出均为**示意**，用于说明接口和流程，不是正式测试案例，也不是评测答案。

## 1. 解决的问题

方法与实验章节最常见的失败不是句子不通，而是**数字没有出处**：初稿写 dropout 0.5，代码默认是 0.0；配置里批大小 128，启动脚本写 64；数据集只写名字不写版本；训练和测试的预处理混在一句话里。读者读得通，却复现不出来，也无从核对。

本 Skill 把“读材料”和“写正文”分开，中间放一层可校验的**事实表**：

1. **脚本抽证据**（`extract_evidence.py`）：从配置、日志、脚本、代码、CSV、说明文档中抽出 `键 = 值（文件:行号）`，把 `data.batch_size`、`--batch-size`、`batch_size=` 归一化成同一个键，自动发现同键异值的冲突。
2. **模型只写一个文件** `work/authoring.md`：事实表（每条事实挂证据编号）+ 缺口追问 + 六类要素覆盖自评 + 带 `{{F001}}` / `{{G001}}` 标记的正文，一次写完。
3. **脚本对齐校验**（`build_result.py`）：逐句检查正文里每个数字是否被同一句中的事实覆盖；事实值是否真的出现在所引证据里；引用的证据编号是否存在；`high` 级冲突是否已有人被追问；六类要素是否都已自评。任何一项不过，`status` 不能是 `success`。
4. **脚本生成全部产物**：正式稿（自动去掉标记，未确认处保留“〔待确认 G001〕”）、标注版、参数表、事实—来源映射、追问清单、修改记录（对比原稿自动生成）、`result.json`、Word 与预览。

因为成稿是由“事实表 + 带标记草稿”推导出来的，**正文里每一处数值都能回溯到文件行号，每一处缺口都对应一个给作者的具体问题**。

与“填空式章节模板”的区别：模板只保证结构齐全；这里结构齐全由要素自评保证，数值正确由证据对齐保证，缺口由追问清单保证，三者都由脚本而不是模型自述来判定。

**先落盘，再完善**：`prepare_case.py` 一条命令跑完，`/app/output` 里就已经有一份完整的、由脚本从证据账本拼出的初版（成稿、参数表、来源映射、追问清单、`result.json`）。模型之后写的内容是在它之上的改进；模型没写或没写全的部分，脚本继续兜底并在 `result.json` 的 `auto_assembled` 与 `uncertainty` 中如实标注来源。这样即使时间或调用预算在中途耗尽，输出目录里留下的也是一份完整、可核验、不编造的产物。

## 2. 环境与安装

- Python 3.8+，脚本只依赖标准库，无需安装任何包。
- 可选：Pillow（Word 的 PNG 预览兜底）、`python-docx`（生成 `.docx`）、PyMuPDF / pypdf / pdfminer / `pdftotext`（PDF 转文本）、LibreOffice（渲染 PDF/PNG 预览）、`pandoc`（生成 `.tex`）。缺少时脚本不报错，只在 `result.json` 的 `anomalies` 中如实说明。
- 评测环境会把本目录安装到 `/skills/weekly-skill`；本地使用时 `SKILL_DIR` 指向本目录。

```
SKILL_DIR/
├── SKILL.md                          入口：触发边界、时间预算、5 步流程、authoring.md 格式、标记语法、异常处理
├── README.md                         本文件
├── scripts/
│   ├── skilllib.py                   公共函数（IO、契约字段归一化、分句、数字识别与掩码）
│   ├── prepare_case.py               第 1 步：读案例、盘点材料、抽证据，并直接生成一版完整产物
│   ├── extract_evidence.py           证据账本：配置/日志/脚本/代码/CSV/JSON/中英文说明的抽取与冲突检测
│   ├── extract_docs.py               PDF / Word / PPT / Excel 转文本（Office 用标准库，PDF 依次尝试多种后端）
│   ├── autodraft.py                  authoring.md 解析；模型没写时的自动事实表、自动追问、自动成稿、补全
│   ├── preview.py                    无 LibreOffice 时用 Pillow + 字体发现把正文渲染成 PNG 预览
│   └── build_result.py               第 2 步：事实校验、正文对齐、冲突处置、生成全部产物与 result.json
├── references/
│   ├── writing-rules.md              六类要素各自要写到什么程度（含反例与改写标准）
│   ├── checklist-and-questions.md    自查清单、按缺口类型的追问模板（中英）、常见失败模式
│   └── evidence-guide.md             证据账本的抽取范围、键名归一化、已知边界、PDF/Office 处理
├── examples/
│   ├── case/                         示意输入：case.json、task.md 与 7 份材料（含一处配置与脚本的冲突）
│   ├── model_output/                 示意：authoring.md（单文件）与等价的四个分文件
│   ├── expected_output/              示意：脚本生成的成稿、参数表、追问清单、修改记录
│   └── README.md                     示例说明与复现命令
└── tests/
    ├── run_example.py                 端到端自查（66 项）
    └── last_run.txt                   最近一次自查的完整输出
```

## 3. 调用步骤

```bash
SKILL_DIR=/skills/weekly-skill            # 本地使用时改为本目录
python3 "$SKILL_DIR/scripts/prepare_case.py" --input-dir /input --work-dir /app/work --out-dir /app/output
#   -> /app/output 已有完整初版；控制台给出契约字段、high 冲突、未能提取的文件、最该动手的 [HIGH]

# （模型）读 task.md 与 work/evidence_index.md，写一个文件 /app/work/authoring.md：
#   ## facts     事实表（紧凑数组行，数值挂证据编号）
#   ## gaps      缺口与追问
#   ## coverage  六类要素覆盖自评
#   ## extra     契约里脚本填不上的字段（通常 {}）
#   ## draft     带标记的正文

python3 "$SKILL_DIR/scripts/build_result.py" --input-dir /input --work-dir /app/work --out-dir /app/output \
        [--base-draft /input/<被修订的原稿>] [--format md|docx|tex]
# 按 [HIGH] 列表修改 authoring.md 后重跑，最多 3 轮
```

目标 6–8 次请求完成一个案例（建账本 1、读材料 1–2、写 authoring.md 1、校验 1、修正 1–2）。`authoring.md` 的字段、标记语法与状态规则见 `SKILL.md` 第 3–5 节。旧的四个分文件（`facts.json` / `gaps.json` / `coverage.json` / `draft.md`）仍然接受，两者同时存在时以 `authoring.md` 为准。

## 4. 输入与输出

**输入**：`/input/case.json`（`output_contract` 支持字符串列表、对象列表、`{"fields":[...]}`、字段规格字典四种写法）、`task.md`、以及实验材料。PDF / Word / PPT / Excel 由第 1 步自动转文本并入账本；扫描件等无文本层的文件会在控制台提示改用环境内的 OCR 工具，提取结果放回 `work/extracted/` 后重跑第 1 步。

**输出**（`/app/output`）：

| 文件 | 内容 |
|-|-|
| `chapter.md` / `chapter.docx` | 正式稿（可编辑），未确认处保留“〔待确认 G###〕” |
| `chapter_preview_p*.png` | 页面预览：有 LibreOffice 时渲染 Word；否则用 Pillow 渲染正文内容，并在 `anomalies` 说明是哪种 |
| `chapter_annotated.md` | 标注版：`[F008←E015,E060]`，事实直接对应证据编号 |
| `param_table.md` / `.csv` | 参数表：名称、取值、单位、作用对象、来源类型、来源定位（文件:行号）、事实编号 |
| `fact_source_map.json` | 全部事实到证据的映射（含原文片段与正文行号） |
| `gaps_and_questions.md` | 追问清单（问题 + 不确认的影响 + 依据）与证据冲突列表 |
| `coverage_report.json` | 六类要素覆盖情况 |
| `change_log.md` / `.json`、`changes.diff` | 对原稿的段落级修改记录（有原稿时） |
| `alignment_report.json` | 全部校验明细（high / medium / low） |
| `result.json` | 输入标识、状态、主结果、来源映射、缺口、待确认项、不确定性、异常、`auto_assembled`、产物哈希，以及 `output_contract` 的每个字段（正文类字段填正文全文，路径类字段填文件名） |

**状态规则**：`success` = 正文已生成、无 `HIGH` 校验项、契约字段全部填上、六类要素均已自评（**声明过的缺口不算失败**）；`partial` = 有未解决的 `HIGH`、要素未评估或契约字段未填，或正文完全由脚本拼出而模型没有写；`failed` = 没有正文。

## 5. 关键方法

- **证据账本与键名归一化**：`SYNONYMS` 把 `lr / lrate / base_lr / learning_rate` 归为一个键，`data.` / `train_` 前缀会被去掉，配置、脚本、日志、代码里的同一个参数因此能相互比对。
- **冲突分级**：静态量（批大小、种子、轮数、版本、数据集名……）不一致判 `high`，必须追问；单文件内随训练变化的 loss/acc 判 `info`。模型漏问的 `high` 冲突和缺失的代码版本 / 依赖清单 / 启动命令 / 基线，脚本自动补成追问。
- **句级数值校验**：正文按句切分，一句话里的每个数字必须被同一句中某个 `{{F###}}` 所指事实的值覆盖。`CIFAR-10`、`ResNet-50`、`FP16`、DOI、哈希、日期、图号/表号/章节号会被识别为标识符而不计为数值（或可用 `{{X:<原因>}}` 豁免）。
- **事实—证据一致性**：事实值里的每个数字必须能在所引证据的原文中找到，模型把 0.1 写成 1.0 会被直接拦下。
- **表格与正文同源**：参数表由事实表生成，正文和表格引用的是同一批事实，不会各说各话。
- **缺口必须可回答**：每条缺口要有具体问题和“不确认的影响”。
- **契约字段兜底**：`output_contract` 的字段名按别名、模糊匹配、关键词依次匹配到自有结构；都匹配不上时，正文类字段填正文全文，其余字段填主结果与产物清单，不留空。

## 6. 适用场景与限制

- 适用：中、英文方法与实验章节的新写、补写、修订；输入为配置、日志、脚本、代码、CSV、数据说明、实验记录、初稿等文本材料，以及 PDF / Word / PPT / Excel。
- 不做：判断材料本身对错（只核对正文与材料是否一致）、补造材料外数据、代替作者裁决冲突、语言润色。
- 中文材料：数字与“学习率为 0.1”这类键值可自动抽取，但覆盖面弱于英文配置/日志；以中文为主的案例需要多读原文，并在 `uncertainty` 注明。
- 证据抽取是启发式的，会有少量噪音键，不会漏掉配置文件里的标量；每文件最多 320 条证据，超长日志的中段不入账本。
- 脚本自动成稿只能给出“设置、数据、参数、结果、取值不一致”这些**有证据支撑的段落**，写不出方法步骤与论述；它是保底，不是替代。

## 7. 自查

```bash
python3 "$SKILL_DIR/tests/run_example.py"
```

对示意案例跑完整流程：单文件 `authoring.md` 与四个分文件两条路径都应得 `success` 且成稿一致；一条命令后 `/app/output` 已有完整初版；模型零输出时脚本仍能成稿并如实标注来源；随后注入错误（引用不存在的证据、事实值与证据不符、正文无来源数字、删除缺口与覆盖自评），确认每类都被拦下并把状态降为 `partial`；输入目录缺失时报 `failed` 而不崩溃。另含回归项：启动脚本 `--seed 42` 与配置 `seed = 1234` 的冲突、单行 JSON 的行号、日志里回显的命令行、PDF 等容器文件不当作文本、Word 表格提取、按修改 `authoring.md` 刷新派生文件、中英文待确认标记。最近一次结果（66 项）见 `tests/last_run.txt`。

## 8. 维护

- 同义词与键名归一化：`scripts/extract_evidence.py` 顶部 `SYNONYMS` / `CANON`；新增学科术语时同步补充。
- 判定为“随训练变化”的键：同文件 `TIME_VARYING`。
- 自动成稿的段落模板与中英文标签：`scripts/autodraft.py`（`ZH` / `EN` 标签表、`element_of` 要素判定、`auto_chapter`）。
- 写作规则与追问模板：`references/writing-rules.md`、`references/checklist-and-questions.md`。
- 版本：`scripts/skilllib.py` 中 `SKILL_VERSION`。
