# 使用说明

## 环境与安装

- Python 3.10+（实测 3.12.11），Linux/macOS 均可；仅用标准库 + Matplotlib + NumPy。
- SciPy 可选：仅 `welch=true` 与 `diagnose.py` 的 Shapiro/Levene 使用；缺失时明确记
  unavailable / 拒绝 Welch，不会静默降级。
- 预装环境优先。需要自行安装时：

```sh
python -m pip install matplotlib numpy scipy
```

- 无需联网、无需 API Key；所有脚本 `model_calls_in_scripts: 0`。

## 最小示例

```sh
python -B flow.py plan.json demo
python -B verify.py demo
```

预期末行：`VERIFIED 16 records 9 eligible 2 groups`。示例金标准见
[SUBMISSION.md](../SUBMISSION.md)：A 组保留 0/2/4/6/48（均值 12，中位数 4，Q1=2，Q3=6，
48 标 review 不删除），B 组均值与中位数 6；第 11–13 条缺失/删失/格式错，第 14–15 条键
冲突，第 16 条越界。

## 命令速查（`K=/skills/weekly-skill`）

| 目的 | 命令 | 产物 |
|---|---|---|
| 单终点分析 | `python -B "$K/flow.py" plan.json run1` | run1/ 全套证据 |
| 独立核验 | `python -B "$K/verify.py" run1` | 校验通过打印 VERIFIED，否则非零退出 |
| 草稿字段画像 | `python -B "$K/autoplan.py" data.csv --out auto [--group arm --id sample --unit mg/L]` | autoplan.json / plan.draft.json / field_dictionary.md |
| 多终点批量 | `python -B "$K/batch.py" batch_plan.json run1` | run1/<name>/ 与 batch.json / report.md |
| 批量核验 | `python -B "$K/batch.py" --verify run1` | 逐端点复核 + 汇总一致性 |
| 相关分析 | `python -B "$K/correlate.py" corr_plan.json corr1` | correlations.json/csv、热图、report.md |
| 相关核验 | `python -B "$K/correlate.py" --verify corr1` | 重算比对 |
| 前提诊断 | `python -B "$K/diagnose.py" run1[/<name>]` | diagnostics.json/md、qq.png/svg |
| 契约检查 | `python -B "$K/contract.py" /input/case.json /app/output/result.json` | 缺顶层键则非零退出 |

完整配方、JSON 形状与字段解释见 [recipes.md](recipes.md) 与
[data_dictionary.md](data_dictionary.md)。

## 在 Harbor 案例中的使用顺序

1. 读 `/input/case.json`、`/input/task.md`（或实际路径）与数据字典，列真实文件、表结构、
   行数、主键；先写诚实的 partial `/app/output/result.json`。
2. 将计划及源数据放进 `/app/work`，运行 `flow.py`（多终点用 `batch.py`，相关用
   `correlate.py`），必要时运行 `diagnose.py`；不要改源文件。
3. 运行对应 `--verify`；检查报告、图、审计表与限制说明。
4. 按原 `output_contract` 从 `analysis.json` 回填 `result.json`，保留 `case_id` 与原字段
   类型，禁止 NaN；运行 `contract.py` 检查顶层键。
5. 复制运行目录与核验输出到 `/app/output/evidence`。

## 边界

- 单终点流程要求一行一个独立分析单元、名义组别、连续终点；配对/重复测量/嵌套设计需把
  数据整理成独立单元或另写脚本并在证据中说明。
- 不做缺失机制识别、实验设计推断、因果推断或任意机器学习模型；Welch 只在目标为均值差、
  独立性成立且抽样分布可辩护时使用。
- 数据适合内存可容纳的小中型表；极大表需先分块/筛选。
- 批量为同一分组下多个终点分别汇总，不执行跨终点模型或多重终点推断。

## 维护

- 变更顺序：改计划 → 换新 run 目录 → 重跑 → `verify.py` 全检 → 对比 `steps.json` 流失、
  `statistics.json`、SVG 位置；输入/计划/代码变化由 `lock.json` 自动拒绝复用旧目录。
- 修改统计/清洗代码后必须同步检查 `verify.py`（它不 import flow，独立复算）并跑
  `python3 scripts/bench.py --out _bench`；金标准见 `references/benchmark.md`。
- 版本号/描述变更记录在 `SUBMISSION.md` 的 “v5 增补” 段；发布前清理 `__pycache__` 与
  临时 run 目录，确认无符号链接、单文件 ≤500KB、总大小 ≤2MB。