# 最小调用示例（示意，非正式测试案例）

本目录用一个小型图像分类实验说明接口和完整使用流程。材料是合成的，输入与输出都不是评测案例，也不代表任何真实实验结果。

## 示意输入 `case/`

| 文件 | 角色 | 说明 |
|-|-|-|
| `case.json` | 任务定义 | `output_contract` 用 `{"fields":[...]}` 写法；`draft` 指向被修订的原稿 |
| `task.md` | 任务说明 | 要求写“实验设置”“参数”两节，所有数值可追溯，缺口需标注并追问 |
| `materials/config.yaml.txt` | 配置 | 批大小 128、学习率 0.1、100 轮、种子 42 等 |
| `materials/train_log.txt` | 日志 | GPU、版本、数据规模、逐轮指标、测试结果 |
| `materials/run.sh.txt` | 启动脚本 | **批大小写的是 64**，与配置和日志冲突 |
| `materials/README_dataset.md` | 数据说明 | 规模、划分、留出 5000 张、预处理 |
| `materials/model.py` | 代码 | `--dropout` 默认 0.0 |
| `materials/metrics.csv` | 指标表 | 逐轮 loss / acc |
| `materials/draft_v1.md` | 原稿 | 批大小 256、学习率 0.01、dropout 0.5 等与材料不符的数值 |

## 示意：模型写出的文件 `model_output/`

- `authoring.md`：**模型为一个案例写下的全部内容，单文件**。五段：`## facts`（30 条事实的紧凑数组行，每条挂证据编号）、`## gaps`（5 条追问）、`## coverage`（六类要素自评）、`## extra`（`{}`）、`## draft`（带 `{{F###}}` / `{{G###}}` 标记的正文）。
- `facts.json` / `gaps.json` / `coverage.json` / `draft.md`：与 `authoring.md` 等价的四个分文件写法，同样被接受；两者并存时以 `authoring.md` 为准。

## 示意输出 `expected_output/`

由脚本对上述输入生成（已标注为示意）：

- `chapter.md`：正式稿，标记已去除，未确认处保留“〔待确认 G001〕”等字样。
- `chapter_annotated.md`：标注版，`[F008←E015,E060]` 把事实直接对应到证据编号。
- `param_table.md`：参数表，每行有来源定位（文件:行号）。
- `gaps_and_questions.md`：追问清单与证据冲突列表。
- `change_log.md`：对原稿的段落级修改记录（原稿中 256 / 0.01 / 0.5 等被改正）。
- `result_summary.json`：`result.json` 的摘要（状态、覆盖、校验汇总、契约字段），完整 `result.json` 因含全部产物哈希而未附。

## 复现

```bash
SKILL_DIR=$(cd "$(dirname "$0")/.." && pwd)     # 本 Skill 目录
T=$(mktemp -d)
# 第 1 步：一条命令，/output 里已有脚本拼出的完整初版
python3 "$SKILL_DIR/scripts/prepare_case.py" --input-dir "$SKILL_DIR/examples/case" --work-dir "$T/work" --out-dir "$T/out"
# 第 2 步：放入模型写的单文件，重新校验并生成
cp "$SKILL_DIR/examples/model_output/authoring.md" "$T/work/"
python3 "$SKILL_DIR/scripts/build_result.py" --input-dir "$SKILL_DIR/examples/case" --work-dir "$T/work" \
        --out-dir "$T/out" --base-draft "$SKILL_DIR/examples/case/materials/draft_v1.md"
```

预期控制台打印 `status: success`、`alignment: high=0`、`contract fields: 6 filled / 6`。
第 1 步单独跑完时状态是 `partial`，控制台会注明“正文由脚本拼出”，`result.json` 的 `auto_assembled` 里 `facts`、`draft`、`coverage` 均为 true。
把 `authoring.md` 草稿里任一事实标记删掉再跑，应看到 `unsourced_number`，状态降为 `partial`。
