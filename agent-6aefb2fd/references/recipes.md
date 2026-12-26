# 扩展流程配方（可选，按 task.md 取用）

所有命令均在 `/app/work` 下执行，`K=/skills/weekly-skill`。内置单终点流程仍是默认路径；
下面的脚本只在任务确实要求多终点、相关、分布前提或 SQL 查询时使用，并在
`/app/output/evidence` 里与主结果一起交付。

## 1. 未知表先画像：autoplan.py

```sh
python -B "$K/autoplan.py" data.csv --out auto --group arm --id sample --unit mg/L
```

输出：`autoplan.json`（逐列画像：numeric rate、unique、min/q1/median/q3/max、候选角色）、
`plan.draft.json`（可交给 flow/batch 的草稿）、`field_dictionary.md`（人读字段字典）。

草稿不是正式计划：`unit` 默认 `REPLACE_ME_UNIT`，`bounds` 默认 `[null,null]`，
`group/id` 可能是按列名或基数猜的，所有待确认项都在 `autoplan.json.needs_confirm`。
必须对照 `task.md` / 数据字典确认后再运行；如果草稿有 2 个及以上数值终点，它就是
`batch_plan.json` 格式。

## 2. 多终点批量：batch.py

`batch_plan.json` 顶层写共享项（`case_id, source, table|sql, encoding, delimiter,
missing, censored, factor, bounds, basis, independent, welch, assumption_evidence`），
再加 `fields: {id, group}` 与 `endpoints`：

```json
{"case_id": "iris", "source": "iris.csv", "fields": {"id": "sample", "group": "arm"},
 "missing": ["", "NA"], "censored": [], "bounds": [0, null], "basis": "UCI Iris snapshot",
 "endpoints": [
   {"name": "sepal_length", "y": "sepal_length", "unit": "cm"},
   {"name": "petal_length", "y": "petal_length", "unit": "cm"}
 ]}
```

```sh
python -B "$K/batch.py" batch_plan.json run1 --jobs 4
python -B "$K/batch.py" --verify run1
```

- 每个端点独立执行 `flow.py` + `verify.py`，产物在 `run1/<name>/`（source/raw/audit/clean/
  statistics/contrasts/report/plot 与主流程完全同构）。
- `batch.json` 记录每个端点的 `status`（verified/failed）、`stage`、`error`、`n_rows`、
  `n_eligible`、`groups`、`statistics`、`contrasts`、`review_rows` 与图路径；一个端点失败
  不影响其他端点。
- `report.md` 是跨端点汇总表和各端点关键数字。回填 `result.json` 时按 output_contract
  取对应端点的 `analysis.json.results`；不要臆造跨端点检验。
- 独立校验：`--verify` 重新对每个 verified 端点调用 `verify.py`，并核对 `batch.json`
  里的统计与子目录 `statistics.json` 完全一致。

## 3. 相关分析：correlate.py

```json
{"case_id": "wine-corr", "source": "wine.csv", "columns": "auto",
 "missing": ["", "NA"], "censored": []}
```

`columns` 可写列名列表或 `"auto"`（非缺失值中 ≥80% 可解析为数值且非缺失 ≥3 的列），
也支持 `table` 或 `sql`。运行：

```sh
python -B "$K/correlate.py" corr_plan.json corr1
python -B "$K/correlate.py" --verify corr1
```

输出：`correlations.json`（每对 `n, pearson_r, pearson_p, pearson_ci95, pearson_p_holm,
spearman_rho, spearman_p`）、`correlations.csv`、`corr_heatmap.png/svg`、`report.md`。
规则：每个配对只保留两列都可解析的行（pairwise complete），不填补；Pearson CI 用
Fisher z，p 用 Holm 跨所有配对校正。Pearson 受离群点影响大，必须同时看 Spearman 与
散点；相关不等于因果，先检查组别混合是否制造了虚假相关。`--verify` 重读源数据重算并
逐项比对，同时核对 CSV 行数与报告表格。

## 4. 前提诊断：diagnose.py

```sh
python -B "$K/diagnose.py" run1                 # 单终点
python -B "$K/diagnose.py" run1/petal_length   # batch 的某个端点
```

读取已验证的 `clean.json`、`statistics.json`、`plan.json`，在同目录写 `diagnostics.json`、
`diagnostics.md`、`qq.png`、`qq.svg`。内容：每组偏度、超额峰度、Shapiro-Wilk W/p、
Q-Q 图；所有组一起做 Levene（中位数中心 = Brown-Forsythe）与方差 max/min 比；
给出检验选择建议。要点：诊断不显著不能证明正态/等方差；Shapiro 在大样本对微小偏离
敏感；独立性无法由数据检验，只能由设计说明；缺 SciPy 或 n<3 时记 unavailable，
不能编造数字。

## 5. SQLite 只读查询：plan 的 sql 字段

`flow.py` / `batch.py` / `correlate.py` / `autoplan.py` 的 source 都可以是 SQLite 文件：
- `"table": "t"`：读取单表或视图全部列；
- `"sql": "SELECT ..."`：单条 `SELECT`/`WITH`，不允许分号、`--`、`/* */`，禁写语句会在
  打开数据库前被拒绝；连接使用 `mode=ro` + `PRAGMA query_only=ON`，遇到 `-wal` 要求先导出
  关闭的一致性快照。

查询执行后再由 `fields` 做列映射，`source.json` 记录 `sql`、`ddl`、`views` 与 `sqlite` 版本。
多表连接先用只读查询核对键基数与左右未匹配数，确认没有多对多放大；`COUNT(*)` 与分组
计数可写进 evidence 说明。

## 6. 交付顺序建议

1. 读 `case.json`、`task.md`、数据字典 → 先写诚实的 partial `result.json`。
2. 视任务选主流程：单终点 `flow.py`，多终点 `batch.py`，相关 `correlate.py`；
   需要前提证据时再跑 `diagnose.py`。
3. 用 `verify.py` / `batch.py --verify` / `correlate.py --verify` 逐个核验。
4. 按合同从 `analysis.json`（或各端点 `analysis.json`）回填 `result.json`，保留原 case_id
   与原字段类型，禁止 NaN；运行 `contract.py` 检查顶层键。
5. 把运行目录（含 `*.json`、`report.md`、图、脚本版本散列）复制到 `/app/output/evidence`，
   并在交付说明里逐项写明完成/失败/无法解释的测量与原因。