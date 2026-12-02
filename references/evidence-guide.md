# 证据账本说明（`extract_evidence.py` 做了什么、没做什么）

## 1. 文件角色与抽取方式

| 角色 | 识别依据 | 抽取内容 |
|-|-|-|
| `config` | `.yaml .yml .toml .ini .cfg .conf .env`，`requirements.txt`、`environment.yml`、`package.json` | `键: 值` 标量，带缩进路径（`data.batch_size`） |
| `log` | `.log .out .err`，文件名含 log / output / stdout | `键 = 值`、`Epoch 3/100 loss=...`、版本、硬件、耗时 |
| `code` | `.py .m .r .jl .c .cpp .h .java .sql` | `argparse` 的 `default=`、大写常量、`seed(…)`、`export` |
| `script` | `.sh .bash .zsh .ps1 .bat`，`Makefile`、`Dockerfile` | `--key value`、`KEY=value`、`pip install x==1.2.3` |
| `table` | `.csv .tsv` | 前 30 行与后 30 行的数值单元格 + 各列 last / min / max（`derived`） |
| `json` | `.json .jsonl` | 递归展开的叶子的标量（`.jsonl` 取首 40 条与末 80 条） |
| `data_doc` | 文件名含 readme / dataset / split / 数据 / 说明 | 同 log 的自由文本模式 |
| `draft` | 文件名含 draft / method / section / 章节 / 原稿 / paper，`.tex` | 同 log 的自由文本模式（原稿里的数值也是证据，但优先级最低） |
| `case` | `case.json` | **不抽取**（它是任务定义，不是材料） |
| `extracted` | `work/extracted/*.md`（模型从 PDF/Office 提取） | 同 log 的自由文本模式 |

每条证据形如 `E017  L14  train_learning_rate = 0.1`：编号、文件行号、键、值、单位、原文片段（前 240 字符）、类别。

## 2. 键名归一化与冲突

- 键名会去掉 `data.` / `train_` / `model_` 等前缀，并把 `-`、空格统一成 `_`，再做同义词映射（`lr → learning_rate`、`bs → batch_size`、`n_epochs → epochs`、`img_size → image_size`、`wd → weight_decay`……，全表见 `SYNONYMS`）。因此配置里的 `data.batch_size`、脚本里的 `--batch-size`、日志里的 `batch_size=` 会归到同一组。
- 同一归一化键在不同文件里取值不同 → `conflicts.json`：
  - `high`：静态量（批大小、轮数、种子、图像尺寸、权重衰减、版本、数据集名等）不一致，**必须追问或说明取舍**；
  - `info`：随训练变化的量（loss、acc、lr 调度、epoch、耗时等）或单文件内的时间序列，仅作提示。
- 学习率：配置里的初始学习率在日志中完全找不到时判 `high`，否则 `info`（可能是调度器导致的变化）。

## 3. 已知边界

- 自由文本的 `键 值` 模式是启发式的，会产生少量噪音键（如 `runs = 92.5`）。噪音不影响正确性：事实只引用你核对过的证据；写入事实前看一眼证据的 `raw` 原文。
- 每个文件最多 320 条证据（首 260 + 末 40），全局最多 4000 条；超长日志的中间部分不会入账本，需要时读原文片段。
- 中文材料的 `键 值` 抽取只覆盖数字与少量模式（“学习率为 0.1”中的“学习率”不是 ASCII 键，不会被抽到）。中文材料为主的案例请多读原文，用 `source_type: data_doc / draft` 并给出对应行号证据；若确实没有可引用的证据条目，用 `author_confirm` 或写入 gap，并在 `uncertainty` 说明“中文材料未被自动抽取”。
- 单位识别只覆盖常见单位（%、px、s、ms、GB、epoch、steps、img/s 等），未识别的单位留在原文里。
- 不抽取：图片内容、表格截图、公式中的常数（PDF 需先经 OCR/文本提取）。

## 4. PDF / Office / 图片材料

1. `prepare_case.py` 已自动处理：Word / PPT / Excel 用标准库解析，PDF 依次尝试 `pdftotext`、PyMuPDF、pypdf、pdfminer。控制台出现 `extract: … needs OCR` 或 `no PDF text extractor` 时，改用环境内工具（`pdf-text-tool`、`ocr-tool`、`pandoc`）提取，结果存为 `work/extracted/<原名>.md`，重跑第 1 步。
2. 保存为 `work/extracted/<原文件名>.md`，**保留段落换行**；页码可用 `<!-- page 3 -->` 注释标出。
3. 重跑第 1 步命令，`extracted/` 会被并入账本，角色为 `extracted`。
4. 提取失败或版面乱序：在 `gaps` 写明哪份材料无法读取，只处理可可靠读取的部分。

## 5. 引用证据的纪律

- 事实的 `evidence` 只填账本中存在的编号；不要写 `E999` 这类不存在的编号“占位”，校验会报 `fact_unknown_evidence`。
- 一条事实的数值必须出现在所引证据的原文中；若数值需要换算（分钟→秒、百分比换算），把原始值写进事实并在 `note` 说明换算，正文中引用换算后的数值时也要让校验能对上：最稳妥的做法是正文中直接使用材料里的原始数值与单位。
- 同一键多条证据（配置 + 日志一致）全部列出，这能直接证明“配置与实际运行一致”。
