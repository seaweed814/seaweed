# 对照基准：evidence-group-flow（0 次模型调用）

## 协议

两条条件跑同一套 10 项机械检查，每条检查的实现、样本和注入缺陷全部公开在
`scripts/bench.py`，任何环境可复跑，不需要模型。

- **条件 A（基线）**：无 Skill 的典型做法——`float()` 失败的行整行丢弃（缺失、
  删失、格式错不分），只删完全相同的重复行，直接算每组均值与 SD。不读字段
  字典，不产出行级审计，不出图，不做独立核验。
- **条件 B（本 Skill）**：`flow.py plan.json run1` → `verify.py run1` 全流程，
  读字段字典、区分缺失/删失/无效、键冲突隔离、离群只标不删、独立复算、
  矢量图 + 报告同源。

## 样本（全部为自备合成样本，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| `example.csv`（16 行，随包） | 1 键重复、1 缺失、1 删失、1 格式错、1 越过下界、1 离群（48，保留标记） |
| `synthetic240.csv`（240 行，bench 内生成） | 6 缺失、4 删失、2 格式错、3 键冲突、1 离群、1 越下界，注入位置见 bench.py 注释 |
| `s3.db`（bench 内生成） | `example.csv` 镜像进只读 SQLite 快照，验证数据库分支与 CSV 分支口径一致 |

## 10 项检查

c1 字段字典落实；c2 缺失/删失区分且不填零；c3 键冲突隔离；c4 行级处置可回查；
c5 组统计独立重算一致（n-1 SD，容差 1e-9）；c6 报告数字与统计/审计同源；
c7 矢量图有效且标记数不少于纳入行数；c8 独立核验通过；c9 复跑确定性（逐字节）；
c10 契约检查功能（缺顶层键报错、补全后通过）。

## 结果（2026-12-21，云主机，Python 3.12.11）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| example.csv | 2/10 | **10/10** | 1.64 s |
| synthetic240.csv | 2/10 | **10/10** | 1.96 s |
| s3.db（SQLite 分支） | —（基线只读 CSV） | **10/10** | 1.68 s |

两样本合计：基线 4/20 → 本 Skill **20/20**。基线仅"组统计自算一致"与"复跑
确定"两项通过；缺失/删失区分、键冲突隔离、行级审计、报告同源、图件、独立
核验、契约检查均为本 Skill 独有。SQLite 分支与 CSV 分支的 clean/statistics
逐字节一致。

## 边界

- 合成样本与平台 3 个正式案例无关；本对照只证明"处理机制可运行、可复算、
  可回查"，不声称任何正式分数。
- 基线是对"无 Skill 常见做法"的机械模拟（bench.py 内 ~40 行），不代表平台
  基础 Agent 的真实输出；正式增益由平台统一对照。
- 组内 n≥4 才启用 1.5 IQR 围栏、离群只标不删等口径以 SKILL.md 为准。
- 复跑两次的产物中 `events.jsonl` 含时间戳，确定性比对只覆盖 JSON 产物。

## v5 扩展能力检查（6 项，2026-12-26，Python 3.12.11）

`scripts/bench.py` 在原有 10 项检查之外追加 6 项机械检查，样本全部在脚本内生成或来自
随包 `example.csv`，同样 0 次模型调用：

| 检查 | 样本与动作 | 结果 |
|---|---|---|
| `v5_sql_readonly_query` | `s5.db`：`obs` 与 `meta` 两表 JOIN + `WHERE batch='b1'`，只读 `sql` 查询 → flow+verify | 通过（60 行） |
| `v5_sql_rejects_write` | 同一计划把 `sql` 改成 `DELETE FROM obs` | 通过（非零退出，报只读 SELECT/WITH 约束） |
| `v5_autoplan_draft` | `autoplan.py example.csv` 不给列名提示 | 通过（猜出 `arm`/`sample`/`reading`，单位占位并列出 ≥3 条 needs_confirm） |
| `v5_batch_isolates_failure` | `wide90.csv` 3 端点：y1（4 处注入错误）与 y2 正常、`broken` 列不存在 | 通过（y1 87 行、y2 90 行 verified，broken 隔离在 flow 阶段；`batch.py --verify` 通过） |
| `v5_diagnostics` | 对 synthetic240 的 run1 运行 `diagnose.py` | 通过（3 组 Shapiro、Levene p、Q-Q PNG/SVG；A 组拒绝正态） |
| `v5_correlation_verified` | `wide90.csv` 的 y1/y2 相关（含 1 个 999 离群点） | 通过（n=87，Spearman>0.8，Pearson CI/Holm 完整；重算比对通过） |

合计：核心 10 项 ×3 样本 = 20/20；v5 扩展 6/6。原始 JSON 见 `assets/bench_report.json`。

## 真实 UCI 数据检查（7 项，2026-12-26）

`scripts/realdata_check.py --out <dir>` 使用 `examples/` 的三份公开 UCI 宽表复跑（0 次模型调用，
约 25 秒），结果见 `assets/realdata_report.json`：

| 数据 | 流程 | 结果 |
|---|---|---|
| UCI Iris（150 行，3 组） | autoplan → 4 终点 batch → `batch --verify` → petal_length 诊断 | 4/4 端点 verified，均 150 行；petal_length 方差 Levene p≈3.1e-8（heterogeneous），三组正态未拒绝 |
| UCI Wine（178 行，3 组，13 数值列） | autoplan → 13 终点 batch → verify → alcohol 诊断 → 13 列相关（78 对）→ `correlate --verify` | 13/13 端点 verified，均 178 行；78 对相关全部 n=178、Holm p 齐全；`total_phenols`–`flavanoids` r=0.865（CI 0.822–0.898，rho=0.879） |
| UCI Concrete（1030 行，2 个实际年龄组） | autoplan → flow Strength → verify → 诊断 | 1030/1030 纳入；age_le_28 均值 31.04、age_gt_55 均值 48.57；两组正态均被拒绝，Levene p=0.067 |

边界：真实 UCI 快照仅用于公开复现，不是平台固定案例；Concrete 的 (28,55] 年龄区间无样本，
只出现 2 组；诊断结果只作为检验选择证据，不构成正态性或独立性证明。

## 复跑

```sh
python3 scripts/bench.py --out _bench                # 产物: _bench/bench_report.json
python3 scripts/realdata_check.py --out _realdata    # 产物: _realdata/realdata_report.json
```
