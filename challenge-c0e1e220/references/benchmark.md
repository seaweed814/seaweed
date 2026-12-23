# 对照基准：auditable-group-contrasts（0 次模型调用）

## 协议

两条条件跑同一套 10 项机械检查，实现、样本与注入缺陷公开在 `scripts/bench.py`。

- **条件 A（基线）**：无 Skill 的典型做法——响应列转 float 失败即整行丢弃、
  不做分组假设检验前置检查，仅 scipy 独立样本 t 检验（等方差）。
- **条件 B（本 Skill）**：`analyze.py <src> plan.json <out>` 全流程 +
  `selftest.py` 内置 8 项自检（reference、SQLite、replay、pairs、multiple
  groups、ranks、conflict、outlier）。

## 样本（全部自备合成，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| `example.csv`（随包，11 行） | 金标准 8 纳入；B 组均值 4.5 vs A 组 2.5，差 2.0 mm，95% CI ≈ [−0.234, 4.234] |
| `synthetic60.csv`（bench 生成） | 60 行注入空值/NA、同 id 冲突、极端值 55、低于下限 −3、乱码 x |
| `paired14.csv`（bench 生成） | 7 对配对设计，1 对不完整 → 6 对分析 |
| `s4.db`（bench 生成） | example.csv 镜像入 SQLite，要求与 CSV 分支数字一致 |
| `assoc40.csv`（bench 生成，v4.6） | 40 对连续观测（y≈0.6x+5+噪声），注入 1 缺失、1 NA、1 非法值、1 完全重复；`design:"association"` 分支：Pearson/Spearman + Fisher-z CI + OLS 斜率/CI + 残差 Shapiro + 散点 SVG |
| `three48.csv`（bench 生成，v4.6） | 3 组×16，`correction:"holm"` + `equal_var:true`：Holm 校正 p、BH 校正复核、经典一元 ANOVA（SS/df/MS/F/p、η²、ω²）、Student t 两两比较 |

## 检查项

c1 按 plan 执行（单位、组序、设计）；c2 审计全覆盖（actions 计数 == 行数）；
c3 假设检验前置（Shapiro-Wilk 每组 + Brown-Forsythe；配对分支换差值 Shapiro）；
c4 分组统计独立复算（n/mean/sd/median/q1/q3，n−1 标准差）；
c5 对比量独立复算（Welch t 的 diff/se/df/t/p/CI，逐项 ≤1e-6）；
c6 CI 与估计量同对象绑定；c7 图件有效（SVG 标记数 ≥ 纳入样本数）；
c8 selftest 全过；c9 复跑逐字节一致；c10 SQLite 分支与 CSV 分支数字一致。

## 结果（2026-12-23，云主机，Python 3.12.11）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| example.csv（金标准 8 纳入，CI [−0.234, 4.234]） | 1/9 | **9/9** | 0.88 s |
| synthetic60.csv（60 行注入缺陷） | 1/9 | **9/9** | 0.87 s |
| paired14.csv（7 对，1 对不完整） | 0/8（基线只做独立样本） | **8/8** | 0.88 s |
| s4.db（SQLite 镜像，与 CSV 一致） | 0/9（基线只读 CSV） | **9/9** | 0.92 s |

v4.6 新增两个分支样本（不计入上表 10 项 CHECKS 合计，`v46_checks` 单列）：

| 样本 | v4.6 自检 | 用时 |
|---|---|---|
| assoc40.csv（关联分支） | **8/8**（a1 与 scipy 逐位一致、a2 账户、a3 状态、a4 假设、a5 散点、a6 OLS CI、a7 复跑、a8 selftest） | 0.87 s |
| three48.csv（Holm + 经典 ANOVA） | **6/6**（h1 Holm p、h2 multiplicity 块、h3 BH、h4 ANOVA/η²、h5 Student t、h6 与 scipy 一致） | 0.88 s |

适用项合计：基线 2/35 → 本 Skill **35/35**。基线仅"复跑确定"（及自复算的
均值统计）通过；审计全覆盖、假设检验、配对设计、CI 绑定、图件与 SQLite
分支均为本 Skill 独有。

## v4.10 新增：秩检验分支补效应量与覆盖（rank）

- 代码：配对 Wilcoxon 的结果新增 `n_pairs`、`n_nonzero`、`rank_biserial=(W+−W−)/(W++W−)`（零差按 zero_method=wilcox 丢弃）；独立 Mann–Whitney 保持 `2U/(n₁n₂)−1`；两者都带 `p_bonferroni`。
- 断言 5 项（v410_checks）：q1 paired14 的 Wilcoxon statistic 与 p 逐位对 scipy；q2 rank_biserial、n_pairs、n_nonzero 与手工 W+ / W− 复算一致；q3 synthetic60 的 Mann–Whitney U 与 rank_biserial 对 scipy 复算；q4 含 1 个零差的 4 对样本 → n_pairs=4、n_nonzero=3、rank_biserial=1/3；q5 three48 三臂 rank 的 3 对比较 p_bonferroni 均等于 min(1, p×3)。
- 结果 5/5；原 35/35 与 v46 14、v47 6/6、v48 8/8、v49 5/5 不变。

## 边界

- 合成样本与平台正式案例（Iris/Wine/Concrete）无关；不声称任何正式分数。
- 基线是"无 Skill 常见做法"的机械模拟，不代表平台基础 Agent 的真实输出。
- 配对分支（paired14）的 c5 按 n/a 计——其估计量是配对 t，与独立样本基线
  不可直接对照；c3 按其差值 Shapiro 口径检查。
- 不把 p 值当效应量、CI 含零即不作"显著"结论的口径以 SKILL.md 为准。

## v4.7 新增：六类交付边界样本（对齐评分「可靠体验」）

计划用极小的合成输入，只断言程序的结构化输出：

| 情形 | 输入 | 断言 | 结果 |
|---|---|---|---|
| 样本量不足 | 每组各 1 个观测 | rc=0，comparisons[0].reason=insufficient observations | 通过 |
| 组内方差为零 | A 组 5,5,5 | reason=constant group，不除零 | 通过 |
| 缺失比例过高 | A 组全缺失 | groups 中 A 的 n=0，reason=insufficient observations | 通过 |
| 字段单位不明 | 响应写成 5mg 之类文本 | actions.invalid=4，include=0 | 通过 |
| 数据库连接失败 | 不存在的 sqlite 路径 | rc=3，failure.json kind=db_connect_failed，有 FAILED.txt | 通过 |
| 输入缺失 | 不存在的 CSV | rc=3，kind=input_missing | 通过 |

合计 **6/6**（报告字段 `v47_checks`，不并入 35 项适用计数）。

## v4.8 新增：分类关联 / 列联表分支（design=contingency）

| 样本 | 内容 | 断言 | 结果 |
|---|---|---|---|
| small22.csv | 2×2：[[13,1],[7,7]] 另加 1 条缺失，期望最小 4.0 <5 | 表与合计、Pearson 卡方与 scipy 一致、Yates 一致、Fisher 精确 p/条件 OR 与 scipy 一致、decision=use_fisher、Cramér's V、记账 29=28+1、points.svg 与 table.csv 产出 | 8/8 |
| big32.csv | 3×2：[[30,10],[20,20],[8,32]]，期望最小 >5 | decision=use_chi_square，df=2，卡方与 scipy 一致 | 同批 8 项内 |

合计 **8/8**（报告字段 `v48_checks`，不并入 35 项适用计数）。

## v4.9 新增：异常值敏感性分析（sensitivity:true）

在 synthetic60 上开 `sensitivity:true`，5 项断言：

| 断言 | 内容 | 结果 |
|---|---|---|
| m1_sensitivity_present | sensitivity.excluded_rows 恰等于 audit 中带 IQR_keep 的行号，且非空 | 通过 |
| m2_pvalue_matches_direct | 剔除后重算的 p 与 scipy.ttest_ind(equal_var=False) 一致（1e-12），n 为 [28,24] | 通过 |
| m3_primary_unchanged | 开/不开该开关，主比较 p 完全一致 | 通过 |
| m4_default_has_no_sensitivity | 不写开关时 analysis.json 无 sensitivity 键（默认行为不变） | 通过 |
| m5_conclusion_flag_is_bool | conclusion_changed 为布尔 | 通过 |

合计 **5/5**（报告字段 `v49_checks`，不并入 35 项适用计数）。

## v411：自动设计与自动方法（报告字段 `v411_checks`）

`design:"auto"` / `method:"auto"` 的判定与理由落盘，9 项机械检查全部通过：

| 检查 | 判据 | 结果 |
|---|---|---|
| a1_auto_detects_paired | 无 groups 的两时间点数据判 paired，并按首次出现顺序推导 groups | 通过 |
| a2_auto_method_mean_on_normal_pairs | 差值 Shapiro 不拒绝正态时主分析为 mean，normality_rejected=false | 通过 |
| a3_auto_method_rank_on_outlier | 小样本含极端离群值时主分析切到 rank，比较块给出 Mann–Whitney | 通过 |
| a4_auto_design_independent_when_ids_do_not_pair | ID 不成对时判 independent | 通过 |
| a5_auto_records_why_and_unverifiable | 每个自动判定都写 why 与 unverifiable | 通过 |
| a6_auto_association_resolves_method | 关联分支按 x、y 正态性解析 Pearson/Spearman | 通过 |
| a7_auto_contingency_records_decision | 列联分支记录 chi-square / Fisher 的选择与最小期望数 | 通过 |
| a8_plan_resolved_written | 最终生效配置另存 plan_resolved.json | 通过 |
| a9_non_auto_plan_untouched | 显式 design/method 的运行无 auto 块、无 plan_resolved.json，主方法不变 | 通过 |

合计 **9/9**（不并入 35 项适用计数）。同时 base 35/35、v47 6/6、v48 8/8、v49 5/5、v410 5/5 保持全绿。

## v4.14 新增：口径不明的追问清单

样本：paired14（auto 判配对）、synthetic60（auto 判独立、无单位列、含被排除取值）、显式 plan。断言 6 项（v414_checks）：q1 auto.questions 存在且每条含 field/issue/evidence/question；q2 每条都有非空证据与问句；q3 ID 对不上时出 id 类问题；q4 组顺序推得时出 groups 方向问题；q5 源表无单位列时出 unit 问题；q6 显式 design/method 时不出 auto 块。结果 **6/6**。

另新增 `references/report_template.md`（六段式结果报告模板，结论与效应量/区间绑定）。

## v4.15 新增：效应量区间、逐臂缺失台账、自助秩区间、Cramér's V 区间

样本：example（独立两组，Welch）、paired14（配对 dz）、paired14+rank_ci（秩自助）、synthetic60（逐臂缺失台账 + missing_warn）、s20 列联表（Cramér's V）。断言 7 项（v415_checks）：

| 断言 | 校验内容 | 结果 |
|---|---|---|
| e1_standardized_ci_endpoints_hit_alpha | `standardized_ci` 包住点值，两端点对应的非中心 t 双尾 p 回代等于 alpha（1e−9） | 通过 |
| e2_hedges_g_relation | `hedges_g` = d×(1−3/(4df−1))，`hedges_g_ci` 同比例缩放 | 通过 |
| e3_paired_dz_ci_is_noncentral_t | 配对分支 `standardized` 为 dz，`standardized_ci` 端点按 dz×√n 回代 p=alpha | 通过 |
| e4_group_ledger_matches_audit | `accounting.by_group` 的 n_rows / included / missing / missing_rate 与 audit.json 逐行重算一致，included 合计=各臂 n 合计 | 通过 |
| e5_missing_warn_flags_only_over_threshold | 不写 missing_warn 时 warnings 为空；写 0.05 时只点名缺失率 0.067 的 A 臂 | 通过 |
| e6_bootstrap_rank_ci_opt_in_and_reproducible | 不写 rank_ci 时 rank 无 ci；显式开启后有 ci 且落在 [−1,1]，同 seed 两次逐位相同，degenerate_fraction 有记录 | 通过 |
| e7_cramers_v_ci_brackets_v | 列联表 `cramers_v_ci` 下界 ≤ 点值 ≤ 上界 ≤ 1 | 通过 |

合计 **7/7**（不并入 35 项适用计数）。同时 base 35/35、v47 6/6、v48 8/8、v49 5/5、v410 5/5、v411 9/9、v414 6/6 保持全绿。另新增 `references/misuse_catalog.md` 与 `plan.template.json`（可复用资源，不参与断言）。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
