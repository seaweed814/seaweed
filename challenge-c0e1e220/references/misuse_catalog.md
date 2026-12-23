# 误用清单与失败案例（统计分析与结果解读）

每条按「常见做法 → 为什么会错 → 本技能的拦截点 → 交付里怎么自查」写。拦截点都是 `analysis.json` / `audit.json` / `failure.json` 里真实存在的字段，可直接核对。

## 1. 只报 p 值，不报效应量与区间
- 常见做法：写「A 组显著高于 B 组，p=0.031」就收尾。
- 为什么错：显著性依赖 n，无法回答「差异多大、估计有多不确定」。
- 拦截点：`comparisons[].standardized`（口径在 `standardizer`）、`standardized_ci`（非中心 t 反演，与 `ci` 同置信度）、`hedges_g` / `hedges_g_ci`（小样本校正 J=1−3/(4df−1)）；`ci` 与 `p_bonferroni` 不一致时脚本内部 `check` 直接报错。
- 自查：结论句里是否同时出现点估计、区间、效应量口径。

## 2. 分母混用：把缺失/无效/重复行算进 n
- 常见做法：表里写「A 组 n=30」，实际纳入统计只有 26 条。
- 为什么错：分母前后不一致，审计无法复算。
- 拦截点：`accounting.by_group` 逐臂给 `n_rows / included / missing / invalid / duplicate / conflict / no_id / excluded / missing_rate / excluded_rate`；`actions` 与 `audit.json` 逐行去向一一对应，`check(counts["include"]==sum(len(data)))` 校验。
- 自查：报告中每个 n 都注明是去重前（n_rows）还是纳入后（included）。

## 3. 缺失比例过高仍照常下结论
- 常见做法：某臂 60% 缺失，照样算均值和 p。
- 为什么错：观测机制不可验证，结论覆盖的人群被悄悄换掉。
- 拦截点：`missing_warn` 设阈值后超限的臂写入 `warnings`；`missing_rate` 逐臂可查；缺失码只在 `plan.missing` 列出的取值上生效，不臆造观测、不填补。
- 自查：是否抄了 `warnings` 原句，并写明「不填补、不外推」。

## 4. 配对数据当独立样本做 t 检验
- 常见做法：pre/post 同一批受试者，直接 `ttest_ind`。
- 为什么错：忽略个体基线，标准误偏大或偏小，自由度也错。
- 拦截点：`design:"paired"` 走 `ttest_rel` 与差值诊断 `difference_diagnostics`，`standardized` 自动改成 `dz`；`design:"auto"` 时 `_detect_paired` 按「恰两组、组内无重复 ID、共同 ID 不少于独有 ID」判定并把 `why` 写进 `auto.design`；配对不齐的 ID 记 `incomplete_pair`，整对剔除且 `check(ids[0]==ids[1])` 校验。
- 自查：`design` 与 `standardizer` 是否匹配（paired ↔ dz，independent ↔ Cohen d）。

## 5. 方差不齐还报 Student t
- 常见做法：默认等方差 t 检验。
- 为什么错：小样本、方差不齐时第一类错误率膨胀。
- 拦截点：独立两组默认 Welch（`method:"Welch t"`，df 用 Welch–Satterthwaite）；`equal_var:true` 才切 Student t 并另出 `anova_classical`（含 eta_squared、omega_squared）；`brown_forsythe` 给出中位数中心 Levene 结果。
- 自查：`comparisons[].method` 与 `df` 是否与检验一致。

## 6. 偏态小样本仍以均值差为主检验
- 常见做法：n=8、明显偏态，照样 Welch t 报 p。
- 为什么错：正态假设不成立，均值差推断不可靠。
- 拦截点：`method:"auto"` 看 Shapiro–Wilk：任一组拒绝正态且最小组 n<20 时以秩检验为主（`auto.method.resolved="rank"` 并写 `why`）；最小组 n≥20 拒绝正态时均值差仍为主，同时出 `auto.rank_check` 复核；`rank` 分支报 Mann–Whitney/Wilcoxon 与秩二列相关，`rank_ci:true` 再给 B=2000 百分位自助区间（记 `degenerate_fraction`）。
- 自查：是否把秩检验写成「中位数差」（应为「分布位置差异」）。

## 7. 多组两两比较不做校正，或校正口径写不清
- 常见做法：三组两两 t 检验，直接拿 0.05 判显著。
- 为什么错：族错误率膨胀。
- 拦截点：`correction` 取 bonferroni/holm/bh，每个比较给 `p_adjusted` 与 `reject`，顶层 `multiplicity` 记 `method/m/alpha`；`ci` 与 `standardized_ci` 的宽度也按同一族 α/m 计算（`confidence` 字段可查）。
- 自查：`p` 与 `p_adjusted` 是否分开写，结论用的是哪一个。

## 8. 把「p>0.05」说成「无差异 / 等效」
- 常见做法：「两组无显著差异，说明等效」。
- 为什么错：区间跨 0 只说明未检出，不等于等效。
- 拦截点：`excludes_zero` 与 `ci` 绑定；`references/report_template.md` 固定写法：区间跨 0 写「未检出差异」，不写「等效」。
- 自查：结论句是否出现「等效 / 没有差异」而无等效界值。

## 9. 看到显著性后再决定删不删离群值
- 常见做法：剔除极端值让 p 变显著（或删掉「不听话」的点）。
- 为什么错：改变分析集去迁就结论。
- 拦截点：每组至少 4 值时按 Q1−1.5 IQR ~ Q3+1.5 IQR 只标记不删，行留在分析集并记 `IQR_keep`，列在 `outliers_retained`；`sensitivity:true` 时另出 `sensitivity` 块重算，并给 `conclusion_changed`，主分析不变。
- 自查：是否报告了 `outliers_retained`，敏感性分析是否单独成段。

## 10. 重复 ID 冲突值随意取一个
- 常见做法：同一 ID 两个不同值，取平均值或第一条。
- 为什么错：无依据的合并改变数据。
- 拦截点：`dedup:"review"`（默认）时冲突行记 `conflict` 不进分析集；只有显式 `dedup:"equal_first"` 才保留首条并把其余记 `duplicate`（`audit.json` 带 `prior` 与 `peer`）；
- 自查：`actions.conflict` > 0 是否在报告里点名原始行号。

## 11. 数据库打不开 / 表不存在，当成空数据继续算
- 常见做法：捕获异常后输出「n=0，无差异」。
- 为什么错：把工具失败伪装成统计结论。
- 拦截点：退出码 3，写 `failure.json`（`kind` 为 `db_connect_failed` / `db_query_failed` / `input_missing` / `corrupt_file` / `rule_or_data_mismatch` 等）与 `FAILED.txt`，`hint` 给出下一步；`KIND_HINT` 明确「不要当成空表，报原句并请对方导出 CSV」。
- 自查：交付里是否区分「缺材料 / 无法判断 / 程序失败」。

## 12. 效应量口径张冠李戴
- 常见做法：配对设计报「Cohen d」，或把 dz 当独立样本 d 比较大小。
- 为什么错：不同标准化口径不可直接对比。
- 拦截点：`standardizer` 明确写 `dz` 或 `pooled SD (Cohen d)`；`standardized_ci_method` 注明非中心 t 反演（Welch df 为近似）。
- 自查：报告里每处效应量都带口径原词。

## 13. 用单位不明的文本值直接入算
- 常见做法：把 "12 cm" "3.2mmol" 当数字。
- 为什么错：量纲不统一或单位不明时数值无意义。
- 拦截点：带单位文本判 `invalid` 并计入 `actions.invalid`，不自动换算；`unit` 必须由工单给出，`auto.questions` 会在源表没有单位列时带证据追问。
- 自查：`invalid` 的原始串是否列出并说明原因。