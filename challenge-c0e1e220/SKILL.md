---
name: auditable-group-contrasts
description: 处理科研表格或 SQLite 数据的描述统计、独立组与配对比较、效应量、置信区间和审慎解读。适用于需要逐行核对分母、假设、比较方向与结论的统计任务。
---

# 从分析集到可复核的差异结论

## 运行顺序

1. 在 Harbor 读取 /input/case.json、实际 task.md、原始数据、数据库、字典和工单。逐项列出 output_contract 的字段名、类型、枚举、精度、附件路径和完成条件。以实际输入版本为准，不能套用网上同名数据或样例结论。原件只读。在 /app/work 工作，尽早将有依据的部分结果存到 /app/output。最多 64 次请求、900 秒，给最终回读预留时间。
2. 先明确研究单位、独立性依据、组别顺序、主要终点和量纲、配对编号、目标参数、比较族、方向、显著性水平、实际重要性阈值及来源。先确定主要分析再看显著性。优先执行工单指定方法；有疑点时保留原分析并标注适用性，另做有清楚标签的敏感性分析。不要把相关问题强制分组，也不要把分类编号当连续值。
3. 打开原始表而非只读元信息。保留输入路径、哈希、行数、字典位置、缺失码和单位转换表。核对数值列的文本、科学计数、空格、单位及小数点，保留 ID 前导零。若需适配，以脚本生成逐行映射，保留转换前值。工单未定义单位时先查原表及元数据，仍不清楚则标未报告，暂停跨单位比较。
4. SQLite 先只读列出表和 PRAGMA table_info，核对真实列、存储类型、空值、键、分组频数、连接前后基数，保留实际 SQL。用主键逐条对照 CSV，核对缺失、类别标签、精度和不同版本的差异。不能把同一数据的两份快照叠加。不要把 SQLite 将非数值字符串转为零的结果当有效观测。查询失败与零行分开报告。无业务主键时仅可用稳定来源行号追溯，并报告无法判定真实重复。相同特征向量可能来自不同样本。
5. 在工作区按工单生成配置和必要的专用代码。下方计算器适用时实际执行。若与契约不符，将其作为交叉检查，直接写并运行适配分析。不能只复述方法或只跑示例。保留真实命令、环境、退出状态、异常日志和中间结果。

## 计算器接口

脚本、配置与合成示例均为本作品原创。Python 3.10+，本地验证 Python 3.12、NumPy 2.3.5、SciPy 1.16.3。优先用已有 scientific Python；本地缺包可用 python -m pip install numpy==2.3.5 scipy==1.16.3（Python 3.12）。Harbor 先检查 environment/resources.yaml 和实际导入版本，离线不依赖安装。旧版 SciPy 缺少 Welch ANOVA 接口时用下述公式独立计算。不要把软件缺失写成科学阴性。

```sh
S=/skills/weekly-skill
cd /app/work
python3 "$S/analyze.py" "$S/example.csv" "$S/plan.json" demo
python3 "$S/selftest.py"
```

正式执行将两个示例路径替换为实际源文件和配置，使用新目录。plan.json 的 source 填字典、工单文件及行号。id、group、outcome 指向不同列，unit 为已统一的量纲，groups 按第一组减第二组排列，类型须与源数据一致。CSV 默认 utf-8-sig 和逗号，可设 encoding、delimiter；数据库加入 table 表名。missing 填字符串列表，SQL NULL 也视为缺失，真零保留。minimum、maximum 为可选含端点物理界限。dedup 设 review，只有工单认可整行相同可折叠才用 equal_first。相同 ID 的不同记录隔离，配对设计按 ID 与组别判重。仅为样本序号相同而非同一受试者时须先构造全局唯一键。

`design:"auto"` 与 `method:"auto"` 用于题面没有指定设计或检验的场合（显式写出 design/method 时行为与旧版逐字节一致，不写 auto 就不出 auto 块）。脚本按 plan 里实际给出的列选分支：有 row/col 走列联，有 x/y 走关联，否则按 group/outcome；`groups` 缺省时按 group 列首次出现顺序推导。是否配对由数据判定：恰有两组、组内无重复 ID、且同时出现在两组的 ID 数不少于只出现在一组的 ID 数时判 paired，否则判 independent 并写明原因。方法由分布判定：任一组常数、或 Shapiro 拒绝正态且最小组 n<20 时以秩检验为主；配对看差值的 Shapiro；最小组 n≥20 且拒绝正态时仍以均值差为主，另出 `auto.rank_check` 的秩检验复核。关联分支的 method:"auto" 按 x、y 的 Shapiro 选 Pearson 或 Spearman，并注明线性未检验、需先看散点。`analysis.json` 的 `auto` 块记录 requested / resolved / why / unverifiable（无法从文件验证的假设，如观测独立性），最终生效的配置另存 `plan_resolved.json` 便于复跑。

design 为 independent 或两时间点 paired。method 为 describe、mean 或 rank。alpha 是双侧错误率。figure 设 strip 生成真实点图，配对连接同一 ID，独立组水平偏移只用于展示。seed 仅作记录（仅当 `rank_ci:true` 时用作自助重采样种子，见下）。每次针对一个连续终点；多个终点按预定比较族跨运行另行校正。

`sensitivity:true` 时另出 analysis.json 的 `sensitivity` 块：剔除带 `IQR_keep` 标记的行（配对按 ID 成对剔除）后，用同一比较方法重算两两比较的 p、差值与区间，给 `n` 与 `conclusion_changed`（是否翻转 alpha 结论），并声明主分析不变；默认不写则不出该块。可选开关（不写则与上述默认行为逐字节一致）：`correction` 取 bonferroni（默认）、holm 或 bh，为同一比较族的每个两两比较补 `p_adjusted`/`reject` 并在 analysis.json 顶层记 `multiplicity`；`equal_var:true` 时两两比较改用合并方差的 Student t（`method` 记 "Student t"），三组及以上另输出 `anova_classical`（SS/df/MS/F/p、eta_squared、omega_squared）。若工单问的是两个连续变量的关联而不是分组对比，用 `design:"association"`：字段写 `id`、`x`、`y`（不再需要 group/outcome），`method` 取 pearson 或 spearman，输出 `pearson`（r、p、Fisher-z CI、r_squared）、`spearman`（rho、p、CI）、`ols`（slope、intercept、se_slope、ci_slope）、`shapiro`（x/y/残差）与可选 `figure:"scatter"` 的 points.svg；未给 CI 时不得声称方向确定。

**效应量区间与逐臂缺失台账（默认输出）**：每个两两比较在 `standardized` 点值之外还给 `standardized_ci`（与 `ci` 同置信度，非中心 t 反演：配对与 Student t 精确，Welch 用其 df 近似，`standardized_ci_method` 已注明）以及 `hedges_g`、`hedges_g_ci` 与小样本校正 `hedges_g_correction`（J=1−3/(4df−1)）。报效应量时点值、口径（standardizer）、方向与 `standardized_ci` 一起写，不得只给点值。`accounting.by_group` 逐臂给 n_rows、included、missing、invalid、duplicate、conflict、no_id、excluded 与 missing_rate、excluded_rate（顶层另给总 missing_rate），缺失段直接引用；可选 `missing_warn`（0–1）为阈值，某臂 missing_rate 超过就在 `warnings` 点名该臂。可选 `rank_ci:true`（仅 method=rank 生效）：秩二列相关做 B=2000 百分位自助，输出 `rank.ci`、`ci_confidence`、`ci_method`、`degenerate_fraction`、`ci_seed`，同一 seed 逐位复现，run.json 记 `random_used:true`；不写则无随机过程。列联分支另给 `cramers_v_ci`（非中心卡方反演，`cramers_v_ci_method` 注明）。

**六类边界速查**（对齐评分「可靠体验」；脚本失败时退出码 3，写 failure.json 的 kind 与 FAILED.txt，不把失败当空数据）：

| 情形 | 程序行为 | 交付里怎么写 |
|---|---|---|
| 样本量不足 | 任一臂 n<2 或配对不齐：comparisons[].reason="insufficient observations"，不算 t 与 CI | 只报描述与分母，写明样本不足无法估计，不给 p |
| 组内方差为零 | 常数臂：reason="constant group"，不输出除零的 t 或无限区间 | 报告该臂取值恒定、方差 0，改用描述或说明检验不适用 |
| 缺失比例过高 | `accounting.by_group` 每臂记 n_rows、included、missing 与 missing_rate；设 `missing_warn` 则超阈值写入 warnings；比例 1 的臂 n=0 仍留在 groups | 报工单阈值与限制，不臆造观测、不填补 |
| 统计假设不成立 | Shapiro 或 Levene 不可用时为空并记原因；偏态小样本改 rank | 写明哪项假设不成立及改用方法，保留原分析与敏感性 |
| 字段单位不明 | 带单位的文本值判 invalid，计入 actions.invalid，不自动换单位 | 列原始串与无效原因，确认单位后再算，不默认等于 plan.unit |
| 数据库连接失败 | 只读 URI 打不开、不是数据库或无该表 → kind=db_connect_failed 或 db_query_failed | 报原句与路径并请对方导出 CSV，不当空表继续 |

## 七个核对点

- **缺失**。逐列、逐组统计原始及有效 n、原因和比例。程序按本终点可用记录处理，配对仅用完整对。另按相同分析集输出组描述和配对差描述。比较排除前后构成，不假定随机缺失。缺失过多按工单阈值报告限制，不臆造观测。
- **异常**。非法数值和越硬界记录不纳入；每组至少 4 个值时，超出 Q1−1.5 IQR 到 Q3+1.5 IQR 标记并保留。复查原始来源、偏态与长尾，必要时另报排除标记值的敏感性，不得因显著性改变去留。
- **重复**。输出原始行号、真实键、冲突成员、保留理由、未配对数量和关联记录。连接后行数增加须解释。独立性由设计支持，不能用正态检验替代。重复随访、聚类和同配方多龄期要检查相关结构，不能把每行都当独立重复。
- **统计假设**。先看分组分布、极端值、样本量及设计，再查 Shapiro–Wilk（3 至 5000 且非常数）和中位数中心 Levene。配对看差值分布。空诊断说明不可用原因。大样本中微小偏离也可能显著，小样本检验不拒绝不足以证明正态。勿按单一 p 值机械切换目标参数。
- **图表**。连续分组用原点和分位数，配对用连线或差值图；连续变量关系用散点图，必要时分层；类别频数用注明分母的条形图。轴标单位、组别、实际 n 和区间种类须与结果表一致。按要求生成可编辑文件及真实 PNG/PDF 预览。表格比图更合适时说明原因。
- **代码运行**。核对原行数等于各互斥去向总和，included.csv 与组 n 一致，配对 ID 一一对应。独立重算主要统计量，保留完整精度，最后展示才舍入。换目录复跑比较业务结果，排除时间戳。随机方法需固定并记录生成器、种子和次数。
- **数据库字段**。保存 schema、查询、原始行键到分析记录的映射和导出版本。数据库若无稳定行序，按键核对，不能仅以 SELECT 返回序号定位。禁止硬编码类别数、官方数值或数据库列名。

## 方法与解释

描述报告均值、样本 SD（n−1）、中位数、线性插值的 Q1/Q3、IQR、范围、偏度和单位；样本不足的统计量标不可估。mean_ci_t 是未校正组均值区间，仅在均值推断适用时解读。独立两组默认 Welch，报告原量纲均值差及其 CI、t、Welch 自由度和双侧 p；标准化补充量 d 使用合并组内 SD。配对以差值为样本，报告配对 t、n对−1 自由度、差值均值 CI 及 dz。组内常数或差值无变异时脚本保守停止相应比较，说明退化原因。

三组以上独立均值用 Welch ANOVA。令 wᵢ=nᵢ/sᵢ²，W=Σwᵢ，S=Σ(1−wᵢ/W)²/(nᵢ−1)，加权均值为 M。F=[Σwᵢ(均值ᵢ−M)²/(k−1)]/[1+2(k−2)S/(k²−1)]，自由度为 k−1 和 (k²−1)/(3S)。总体检验不指明哪组不同。脚本全对比较 m=k(k−1)/2，校正 p=min(1,mp)，每对均值差用 1−α/m 区间，逐项复核区间排零与校正结论。工单要求普通 ANOVA 时另算 SS、df、MS、F 和 η²=SS组间/SS总，不能给 Welch F 套用普通 η²。

严重偏态小样本且目标为分布或秩时，rank 以 Mann–Whitney 或配对 Wilcoxon 为主，多组先看 Kruskal–Wallis。独立组秩二列相关方向按 2U/(n₁n₂)−1；配对 Wilcoxon 在 comparisons[i].rank 里给 matched-pairs rank-biserial (W+−W−)/(W++W−)（零差按 zero_method=wilcox 丢弃，同时给 n_pairs、n_nonzero），两者都带 p_bonferroni。注明并列、零差、精确或近似算法及对称性条件。相同形状缺少依据时不能解读为中位数差。脚本附带的均值检验仅作敏感性分析；均值 CI 不可配给秩检验或标准化效应。若要求秩或标准化量的区间，另按独立单位分组重采样，配对整对抽取，报告区间算法及退化比例，小样本警示不稳定。

若问题是连续关联，优先保留原尺度，检查散点、离群、线性与分层，按目标选 Pearson 或 Spearman，记录成对完整 n、方向和区间（`design:"association"`，字段 id/x/y，method 取 pearson 或 spearman，figure 取 scatter）。

若是分类关联用 `design:"contingency"`（字段 id/row/col，row、col 为两个分类列，figure 可设 bar 出堆叠比例图）：按首次出现顺序固定行列水平，输出 r×c 表、行/列合计、期望频数、`min_expected`、期望<5 的格子数、Pearson 卡方（不做连续性校正，df=(r−1)(c−1)）、Cramér's V。2×2 另给 Yates 校正卡方与 Fisher 精确双侧 p、条件 MLE 比值比及 Woolf 对数 CI；`decision` 在 min_expected<5 时取 use_fisher 并把 `p_primary` 换成 Fisher p，否则用卡方 p，`warnings` 写明期望频数告警，`reject` 按 alpha 判定。表另存 table.csv（含行列合计）。

脚本不处理复杂重复测量、生存分析、聚类模型或实验设计。

## 示例与最终交付

合成示例中 id 是独立样品，arm 是组别，response 为非负毫米值。第 9 行完全重复第 8 行，第 10 行 NA，第 11 行负值。B 为 3,4,5,6，A 为 1,2,3,4。参考差 2 mm，样本方差各 5/3，SE=√(5/6)，df=6，双侧 p=23/324，95% CI 约 [−0.234,4.234] mm。参考定位为 example.csv 及 plan.json，手算见 selftest.py，未舍入数值容差 1e−10。可接受解读为 B 的样本均值更高，区间兼容零及反向小差异，无法确证方向或等效。未给实际重要性阈值，不能宣称实际获益。

逐条写明估计对象、比较顺序、样本量、估计与单位、置信水平及区间、检验与校正、实际阈值、局限和证据坐标。区间描述估计不确定性，不能当作个体取值范围。观察性差异不推因果。主观选择保留参考判断、出处、可接受替代及不确定性。

analysis.json 为中间结果，配合 audit.json、included.csv、fields.json、run.json、配置、脚本及图逐项核对。最终 /app/output/result.json 必须保留原 case_id 和 output_contract 全部字段、类型及约定文件名。按契约附可复跑代码、真实运行日志、来源定位和变更，封闭结构把额外说明放入允许附件。区分缺材料、无法判断、程序失败和部分成功。回读最终文件，验证相对路径、单位、非有限数、组别方向、有效分母和显著性叙述。

**口径不明先追问**：用了 auto 时，`analysis.json` 的 `auto.questions` 会逐条给出 field / issue / evidence / question——配对 ID 对不上、组顺序与差值方向、源表没有单位列、被排除的取值、无法从文件验证的假设，都会带着证据问出来，而不是替你假定。把这些问题原样交给用户确认，未确认前结论只按已验证的条件表述。显式写 design/method 时不出该块。

**可复用资源**：`references/report_template.md` 是结果报告模板（数据口径、描述、方法依据、结论与区间绑定、边界未决、复跑六段），把 analysis.json 的数字填进去即可；`plan.template.json` 是可复制的最小配置骨架（分组/关联/列联三种写法见 `_note`）；`references/misuse_catalog.md` 是 13 条常见误用与失败案例，每条给出 analysis.json 里的拦截字段，写「局限」或评审他人报告时逐条对照；`selftest.py` 是金标准自检，`references/benchmark.md` 是评分对照表。
