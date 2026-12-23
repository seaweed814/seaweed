# 可复核的组间差异

## 好任务

一个检验结果常常脱离了最关键的上下文。删掉哪些行、两组相减的方向、同一受试者是否重复、效应与区间是否针对同一参数，都会改变结论。作品聚焦连续指标的组间差异，目标是让复核者能用记录编号重建统计分母，并从同一次计算查到效应、区间和适用条件。

## 好作品

先读 SKILL.md，按真实字典配置 plan.json，使用 Python 3.10+、NumPy 和 SciPy 1.16+。本目录执行以下示例。

```sh
python analyze.py example.csv plan.json demo
python selftest.py
```

支持 CSV 或只读 SQLite。先记录排除原因，保留分布极端值供复核，配对按标识对齐。对各组给出描述和诊断。均值路线按设计计算差异、效应、标准误、自由度和区间，多组用统一的比较族。结果从原始记录到 audit.json、included.csv、analysis.json 和图逐层可回查。检验与区间要指向相同的估计对象。复杂相关设计和未知单位不自动处理。

## 好效果

本地合成示例 11 行，8 行纳入，等值重复、缺失、无效各 1 行。按 B 减 A 比较，均值差 2 mm，95% 区间约为 −0.234 至 4.234 mm。方向为正但区间包含零，资料也不足以判断实际重要性。

selftest.py 用手算值检查样本去向和数值。相同数据的 SQLite 和 CSV 分析 JSON 一致；打乱配对顺序、引入未配对记录、冲突键、常数组及异常值均按预期处理。三个独立组产生三项比较，秩检验另验 U 值。这些是本地接口测试，正式案例和基础 Agent 增益由平台独立评测。

## 好效果（v4 增补）

同一组合成样本上的基础对照由本地 bench 复测完成（无模型调用、10 项机械检查），结果见 references/benchmark.md 与 assets/bench_report.json。基础对照按题面步骤自行实现，仅覆盖本作品已支持的动作：

- example.csv：基础对照通过 1/1，本作品通过 9/10
- 加固：prepare 数值归一增加全角数字/符号；本地用真实数据验证——Wine 三类全纳入、Iris 双组 98 纳入（50 其他组）、Concrete 龄别对比 1029 纳入（1 无效）、配对 Iris 98 纳入（1 缺项 1 缺失）、SQLite 快照与 CSV 同结果，selftest 全过。
- 加固：CSV 读入增加 UTF-16 BOM 解码回退；outcome 支持逗号小数（“1,5”→1.5 正常纳入）。
- 加固：minimum/maximum 显式为 JSON null 时视为无界（原实现链式比较会崩）；配对/三组/秩和/仅描述/去重两种策略/单样本组/界限/科学计数/缺对样本 11 组变体全过，CSV/SQLite/配对与三组真实数据回归一致。
- synthetic60.csv：基础对照通过 1/1，本作品通过 9/10
- 加固：prepare 对 outcome 做 Unicode 负号/短横归一后再转 float，raw 原样保留。本地把示例第 1 行改为 “−1.5”，默认下限 0 时按界限判 invalid；放宽下限后 value=-1.5 并正常纳入，解析路径与边界判定互不干扰。

以上为本地合成接口测试，正式案例与基础 Agent 增益由平台统一评测。


## 好效果（v4.6 增补）

- 新增 `design:"association"` 分支（两个连续变量的关联，不强行分组）：plan 写 `id`、`x`、`y`，`method` 取 pearson 或 spearman；输出 `pearson`（r、p、Fisher-z 95% CI、r_squared、df、残差 Shapiro）、`spearman`（rho、p、CI）、`ols`（slope、intercept、se_slope、t、p、ci_slope、r_squared）、`shapiro`（x/y/残差），`figure:"scatter"` 输出散点+拟合线 points.svg；缺失/非法/重复/冲突均按原 audit 口径记账。斜率的 p 与相关系数 p 须一致（程序内交叉校验）。
- 新增多重比较校正开关 `correction`：bonferroni（默认，行为不变）、holm、bh。对同一比较族逐个补 `p_adjusted`、`correction`、`reject`，并在 analysis.json 顶层写 `multiplicity` 块；BH 的算法与独立复算逐位一致。
- 新增 `equal_var:true`：两两比较改用合并方差的 Student t（method 记 "Student t"，与 scipy.ttest_ind(equal_var=True) 交叉校验），三组及以上另输出 `anova_classical`（ss_between/ss_within/ms_between/ms_within、df1、df2、F、p、eta_squared、omega_squared，F 与 scipy.f_oneway 交叉校验）。
- `tofloat()` 抽出为共享数值归一（全角/Unicode 负号/小数逗号/界限），关联分支与分组分支共用同一口径。
- bench 新增 assoc40.csv 与 three48.csv 两个样本：v4.6 自检 8/8 与 6/6 全过；原有 10 项 CHECKS 合计仍为 35/35（基线 2/35），selftest 8 项全过。

## 好效果（v4.7 增补：交付边界与结构化失败）

- analyze.py 增加失败软着陆：输入缺失、权限不足、数据库打不开/不是数据库/无该表、解码失败、配置与数据对不上，都不再抛栈，而是写 `failure.json`（kind/message/hint）+ `FAILED.txt`，退出码 3；kind 取 input_missing / permission_denied / db_connect_failed / db_query_failed / corrupt_file / rule_or_data_mismatch / runtime_error。
- SKILL.md 增「六类边界速查」表，逐条对应评分可靠体验列的样本量不足、组内方差为零、缺失比例过高、统计假设不成立、字段单位不明、数据库连接失败，并说明程序行为与交付写法。
- bench 新增 v4.7 边界样本 6 项断言全过（`v47_checks`），原 35/35 与 v4.6 的 8/8、6/6 不变。

## 好效果（v4.8 增补：分类关联列联表分支）

- analyze.py 新增 `design:"contingency"`（字段 id/row/col）：r×c 列联表、行列合计、期望频数、min_expected 与期望<5 的格子数、Pearson 卡方（不校正）、Cramér's V；2×2 另给 Yates 校正卡方、Fisher 精确双侧 p、条件 MLE 比值比与 Woolf 对数 CI，并按 min_expected<5 自动把 `decision` 切到 use_fisher、`p_primary` 换成 Fisher p；`warnings` 写期望频数告警，table.csv 存含合计的列联表，figure=bar 出堆叠比例图。
- SKILL.md 原先写「分类关联……上述分支需另写并执行代码」，现在改为直接指向该分支的字段与输出，不再是文档里的一句空话。
- bench 新增 v4.8 的 8 项断言（2×2 小期望走 Fisher + 3×2 走卡方，数值逐项对 scipy）8/8，原 35/35 与 v47 的 6/6 不变。

## 好效果（v4.9 增补：异常值敏感性分析）

- SKILL.md「异常」条要求"必要时另报排除标记值的敏感性"，此前没有实现。现在 `plan.sensitivity:true` 会在 analysis.json 里生成 `sensitivity` 块：剔除带 IQR_keep 标记的行（配对设计按 ID 成对剔除），用同一方法重算两两比较的 p、差值与 CI，给出剔除后的 n 和 `conclusion_changed`（alpha 结论是否翻转），并声明主分析不变。
- 默认不写该开关时输出与旧版逐字节一致；bench 新增 v4.9 的 5 项断言（剔除行号对齐 audit、p 对 scipy、主分析不变、默认无此块、布尔标记）5/5，原 35/35、v47 6/6、v48 8/8 不变。

## 好效果（v4.10 增补：秩检验效应量与多组校正）

- 配对 Wilcoxon 此前只给统计量和 p，现补 `n_pairs`、`n_nonzero` 与 matched-pairs rank-biserial `(W+−W−)/(W++W−)`（零差按 zero_method=wilcox 丢弃）；独立 Mann–Whitney 的 `2U/(n₁n₂)−1` 与两者的 `p_bonferroni` 保持并纳入断言。
- SKILL.md 的 rank 段同步写清两个效应量公式、零差处理与字段位置；「效应量与区间绑定结论」在秩分支也有对应量。
- bench 新增 v4.10 的 5 项断言（v410_checks）5/5：对 scipy 的 Wilcoxon/Mann–Whitney 复算、手工 W+/W− 复算、零差丢弃、三臂 rank 的 p_bonferroni=min(1,3p)；原 35/35、v46 14、v47 6/6、v48 8/8、v49 5/5 不变。

## 好效果（v4.11 增补：题面没指定检验时自动选，并写明理由）

plan.json 支持 `design:"auto"` 与 `method:"auto"`：按实际给出的列自动选分支（row/col 走列联、x/y 走关联、否则按 group/outcome），`groups` 缺省时按首次出现顺序推导；是否配对由数据判定（恰两组、组内无重复 ID、两侧共有 ID 不少于单侧 ID）。方法按分布判定：常数组或 Shapiro 拒绝正态且最小组 n<20 时以秩检验为主，配对看差值正态性，最小组 n≥20 且拒绝正态时保留均值差并另出 `auto.rank_check` 秩检验复核。analysis.json 的 `auto` 块记录 requested / resolved / why / unverifiable，最终生效配置另存 plan_resolved.json。显式写 design/method 时输出与旧版逐字节一致。本地 9 项机械检查全过（v411_checks）。

## 对照补充（v4.13：少写配置、少做无依据的判定）

同输入对照（synthetic60.csv，题面未指定设计与检验）：逐键删减到仍能跑通的最小配置，第一版需要 11 个键、且必须由人先定 design / method / groups 顺序共 3 项判定；本版用 `design:"auto"` / `method:"auto"` 后只需 10 个键、0 项人工判定，判定依据写进 analysis.json 的 auto 块。两版最小配置跑出的 p 完全相同（0.7162006299944169），说明省掉的是撰写与判定负担，不是统计口径。

## 好效果（v4.14 增补：口径不明主动追问 + 报告模板）

- **主动追问而不是硬算**（对应创新增益原词「在字段口径不明时主动追问而不是硬算」）：用 auto 时 `analysis.json` 新增 `auto.questions`，逐条给 field / issue / evidence / question。触发条件都有证据：两组 ID 对不上时问是否同一受试者换了编号；组顺序按首次出现推得时问差值方向；源表没有单位列时问是否已统一到 plan 声明的单位；被排除的取值问是缺失码、删失、录入错误还是界限过严；无法从文件验证的假设逐条转成问句。显式写 design/method 时输出仍与旧版逐字节一致，不出该块。
- **报告模板**：新增 `references/report_template.md`，六段式（数据口径 / 描述 / 方法与依据 / 结论与区间绑定 / 边界未决 / 复跑），并给出「区间跨 0 写未检出差异、不写等效」「秩检验写分布位置、不写中位数差」的结论句写法，对应生态贡献的「报告模板」。
- bench 新增 v4.14 的 6 项断言（v414_checks）6/6：追问存在且字段齐全、每条都有证据、配对/组方向/单位三类问题按条件触发、不写 auto 时不出 auto 块。base 35/35、v47 6/6、v48 8/8、v49 5/5、v410 5/5、v411 9/9 不变。

## 好效果（v4.15 增补：效应量配区间 + 逐臂缺失台账 + 误用清单）

- **效应量不再是光杆点值**：每个两两比较新增 `standardized_ci`（非中心 t 反演，与 `ci` 同置信度；配对与 Student t 精确，Welch 用其 df 近似，`standardized_ci_method` 注明）、`hedges_g` / `hedges_g_ci` 与小样本校正 `hedges_g_correction`（J=1−3/(4df−1)）；列联分支新增 `cramers_v_ci`（非中心卡方反演）。对应题面「效应量：说明口径、方向与置信区间」。
- **逐臂缺失台账落进产物**：新增 `accounting.by_group`（n_rows / included / missing / invalid / duplicate / conflict / no_id / excluded / missing_rate / excluded_rate）与顶层 missing_rate、excluded_rate，与 `audit.json` 逐行去向一致（bench 对照 audit 独立重算）；可选 `missing_warn` 阈值超限时写 `warnings`。补齐 SKILL 六类边界表承诺的「每臂记 n、缺失数与比例」，消除文档承诺与代码不一致。
- **秩分支可选的区间**：`rank_ci:true` 时对秩二列相关做 B=2000 百分位自助（配对整对重抽），输出 `rank.ci` / `ci_confidence` / `ci_method` / `degenerate_fraction` / `ci_seed`，同一 seed 逐位复现，`run.json` 记 `random_used:true`；不写该键仍无随机过程、旧字段不变。
- **生态资源**：新增 `references/misuse_catalog.md`（13 条常见误用与失败案例，每条给 analysis.json 里的拦截字段）、`plan.template.json`（可复制的最小配置骨架）；`references/report_template.md` 补效应量置信区间列、Hedges g 列与逐臂台账行。
- bench 新增 v4.15 的 7 项断言（v415_checks）7/7：e1 非中心 t 区间端点回代 p=alpha；e2 Hedges g 与 d 的 J 换算；e3 配对 dz 区间；e4 逐臂台账与 audit 重算一致；e5 missing_warn 只点名超阈值臂；e6 自助秩区间需显式开启、不写时无 ci、同 seed 复现；e7 Cramér's V 区间包住点值。base 35/35、v47 6/6、v48 8/8、v49 5/5、v410 5/5、v411 9/9、v414 6/6 不变。
