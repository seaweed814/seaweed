# 字段字典

## 一、输入计划字段（plan.json / batch_plan.json / corr_plan.json）

| 字段 | 必填 | 含义 | 取值与口径 |
|---|---|---|---|
| `case_id` | 是 | 案例标识 | 与 `/input/case.json` 的 `case_id` 相同，回填 `result.json` 不改写 |
| `source` | 是 | 数据文件 | 相对计划文件的路径或绝对路径；CSV 或 SQLite 快照 |
| `table` | 二选一 | SQLite 表/视图名 | 读取整表；表不存在时报可用表列表 |
| `sql` | 二选一 | 只读查询 | 单条 `SELECT`/`WITH`；禁止分号、`--`、`/* */` 与写语句 |
| `encoding` | 否 | CSV 编码 | 默认 `utf-8-sig`；UTF-16 BOM 自动回退 |
| `delimiter` | 否 | CSV 分隔符 | 默认 `,` |
| `fields.id` | 是（可 null） | 观察键列 | 无可靠键时设 null，用 1 起记录序号；重复/冲突按 SKILL 规则处置 |
| `fields.group` | 是 | 名义组别列 | 留空字符串视为缺失；控制字符归一为空格并打 `control` |
| `fields.y` | 是 | 连续终点列 | 解析失败/缺失/删失不填零 |
| `unit` | 是 | 目标单位 | 不可为空；批量计划可写顶层并在端点覆盖 |
| `factor` | 是 | 换算乘数 | 正有限数，目标值 = 解析值 × factor |
| `bounds` | 是 | 闭区间 `[lo, hi]` | 未知端写 `null`；落在界外打 `outside`（只标不删） |
| `missing` | 是 | 缺失标记列表 | 必含 `""`；区分大小写；数值 0 不得列入 |
| `censored` | 是 | 删失/未检出标记 | 与 `missing` 不得交叉；不填零 |
| `basis` | 是 | 口径与依据 | 写清证据位置、单位、设计、纳入规则与选择原因 |
| `independent` | 是 | 独立性 | 默认 false；只能由设计证明，不能由数据检验 |
| `welch` | 否 | Welch 两两检验 | 需 `independent=true` + 非空 `assumption_evidence`；Holm 校正全部配对 |
| `assumption_evidence` | 条件 | 均值推断依据 | `welch=true` 时必填 |
| `font` | 否 | Matplotlib 字体 | 需覆盖组名、单位和终点列名字形；缺字拒绝出图 |
| `endpoints` | batch | 端点数组 | `[{name, y, unit, bounds, basis}]`；继承顶层共享字段 |
| `columns` | corr | 相关分析列 | 列名列表或 `"auto"`（有效值 ≥80% 可数值化且 ≥3 行） |

## 二、输出文件与关键字段

### 单终点 run 目录（`flow.py` + `verify.py`）

| 文件 | 关键字段 |
|---|---|
| `source.json` | `source_sha256, columns, n`；SQLite 另有 `sql/table`、`ddl`、`views`、`sqlite` |
| `raw.json` | 原样记录数组（1 起行号对应数组下标） |
| `plan.json` | 实际执行的计划副本 |
| `audit.json` | 每行 `row, id, group, y, flags[], action, screen`；`action` 优先级为 conflict → duplicate → no_id → no_group → missing → censored → invalid → outside → keep |
| `steps.json` | 每步 `rule, removed, remaining, numeric{n,mean,sd,min,q1,median,q3,max}`，剩余数逐级守恒 |
| `clean.json` | 纳入行（`action=keep`）及其 `screen`：`inside / review / small_n` |
| `statistics.json` | 每组 `n, mean, sd(n-1), min, q1, median, q3, max`（线性分位数） |
| `contrasts.json` | Welch 两两比较：`left, right, difference, t, df, p, ci95, holm` |
| `marks.json` | 每个观测的 `[x, 面板内高度]`，供 SVG 几何核对 |
| `plot.svg / plot.png` | 原始点 + 中位数菱形 + Q1–Q3 段；review 用叉号；>40 组分面 |
| `report.md` | 同源报告：Source、处置计数、每组 `组名 \| {统计 JSON}`、contrasts JSON |
| `analysis.json` | `case_id, status=verified_component, sources, results, contrasts, uncertainty, changes, review_rows, versions` |
| `hashes.json` | 除三文件外所有产物 sha256；`verify.py <dir>` 终检逐项核对 |
| `status.json / events.jsonl` | 状态与阶段日志（含错误 stage/error） |

### 扩展脚本

| 文件 | 关键字段 |
|---|---|
| `batch.json` | `case_id, n_endpoints, n_verified, verified_all, endpoints[]`（`status, stage, error, n_rows, n_eligible, groups, statistics, contrasts, review_rows, plot`） |
| `batch_run/report.md` | 端点总表 + 每端点 `组名 \| {统计 JSON}`、contrasts、图路径、失败原因 |
| `correlations.json` | `pairs[]`：`x, y, n, n_excluded, pearson_r, pearson_p, pearson_p_holm, pearson_ci95, spearman_rho, spearman_p` |
| `correlations.csv` | 与 `pairs` 同字段的表格，便于直接引用 |
| `corr_heatmap.png/svg` | Pearson r 热图（±1 色标；k≤12 标数值） |
| `diagnostics.json` | `groups{组: n, mean, sd, skewness, excess_kurtosis, shapiro_w, shapiro_p, normality_at_alpha}`、`variance{levene_stat, levene_p, variance_ratio_max_min, variance_at_alpha}`、`recommendation`、`notes` |
| `qq.png/svg` | 每组 Q-Q 图（理论正态分位 vs 观测值） |
| `autoplan.json` | 列画像 `profiles{列: kind, nonblank, unique, numeric_count, numeric_rate_nonblank, min..max, examples}`、`proposed{id, group, endpoints}`、`needs_confirm[]` |
| `plan.draft.json` | 草稿计划（单终点同 plan，多终点同 batch_plan） |
| `field_dictionary.md` | 人读字段画像表 + 待确认清单 |

## 三、计算口径

- 均值 = 算术平均；SD = 样本标准差（n−1）；分位数用线性插值（与 `statistics.quantiles(method='inclusive')` 一致）。
- 组内异常筛查：n≥4 才启用 1.5 IQR 围栏，只标 `review` 不删除；n<4 标 `small_n`。
- Welch：`difference = left − right`，双侧 p，`ci95` 为逐对 95% 非同时区间，`holm` 为 Holm 校正 p。
- 相关：pairwise complete（两列均可解析才纳入该对，不填补）；Pearson CI 用 Fisher z：
  \[
  \mathrm{atanh}(r) \pm 1.95996 / \sqrt{n-3},\quad \text{再取}\ \tanh
  \]
  Holm 校正覆盖所有检验对；Spearman 用平均秩处理并列。
- Levene 使用中位数中心（Brown-Forsythe）； Shapiro-Wilk 仅在 3≤n≤5000 时计算，否则记 unavailable。