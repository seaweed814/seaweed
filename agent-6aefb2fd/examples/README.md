# 真实数据样例（UCI 公开数据集快照）

这三份宽表由 UCI Machine Learning Repository 的公开快照整理而来，只用于复跑真实数据检查
（`scripts/realdata_check.py`），**不是**平台固定案例，也不代表正式评分。原始文件从
项目 `realcases/` 读入后转为带表头的宽表并加上分析键：

| 文件 | 行数 | 来源与变换 |
|---|---|---|
| `uci_iris_wide.csv` | 150 | Bezdek Iris 变体（无表头 4 数值 + 类名）。列：`sample`（i001…）、`arm`（species）、`sepal_length`、`sepal_width`、`petal_length`、`petal_width`（cm） |
| `uci_wine_wide.csv` | 178 | UCI Wine（无表头 1 类 + 13 数值）。列：`sample`（w001…）、`wine_class`（class1/2/3）、`alcohol`、`malic_acid`、`ash`、`alcalinity_ash`、`magnesium`、`total_phenols`、`flavanoids`、`nonflavanoid_phenols`、`proanthocyanins`、`color_intensity`、`hue`、`od280_od315`、`proline` |
| `uci_concrete_wide.csv` | 1030 | UCI Concrete Compressive Strength。列：`sample`（c0001…）、`age_bin`（`age_le_28`≤28 / `age_29_55` / `age_gt_55`）、`Cement`…`Age`、`Strength` |

说明与边界：

- 数值保持原始精度，未填补、未删行；`uci_concrete_wide.csv` 的年龄分箱只用于让流程有名义
  组别，不构成科学结论；`age_29_55` 在原始数据中无样本，因此只有 2 组入选。
- 数据只做公开数据集复现用途，版权/引用归 UCI 与原作者；正式任务仍以 `/input` 下的数据为准。
- 复跑：`python3 scripts/realdata_check.py --out _realdata`（0 次模型调用，约 15–20 秒），
  汇总写入 `_realdata/realdata_report.json`。