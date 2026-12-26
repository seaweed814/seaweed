---
name: source-linked-figures
description: 从真实科研表格或 SQLite 生成具有源行对应关系的可投稿图、图注、作图代码和核验记录。适用于多面板组间分布比较、多变量相关热图、连续变量关系/趋势图、图表选择与发表级导出，尤其适合需要逐点复算、图表选型依据和防止视觉误导的任务。
---

# 源数据到发表图件的逐元素复核

## 先确定必须交什么

读取 `/input/case.json`、实际 `task.md`、`output_contract` 和可见资源清单，逐项记录 `case_id`、语言、图型、统计口径、面板顺序、尺寸、文件名、单位、精度、JSON 类型与必需附件。检查真实数据文件、数据字典与 SQLite，不能按题名猜数据、使用网络同名版本或复制示例答案。工单有明确图型或分析要求时优先满足；`task.md` 明确要求箱线图时在 `panels` 配置中设 `show_box: true`。

在 `/app/work` 只对副本操作，正式交付到 `/app/output`。必须实际运行绘图代码，不能用建议、脚本、图像描述代替图件。64 次请求、900 秒内先生成可用的真实图件和部分结果，预留末段时间给渲染、回读与写入 `result.json`。随附工具覆盖四类图：多面板组间分布（1–16 面板、2–12 组）、相关热图（2–26 变量）、连续 x–y 关系散点（可选分组与 OLS 趋势）以及兼容旧版的单面板 compare/scatter。工单要求其他图型、特殊布局或语言时，在工作区写专用脚本并实际运行，沿用下述源行映射、图注同源和独立核验原则；绝不能为套用模板改变问题。

## 推荐工作流（先画像、再选型、再渲染、再核验）

1. 先用 `profile_data.py` 扫描 CSV/SQLite，生成列画像、图型推荐和配置草稿；它只做推荐，不替代阅读 `task.md` 和字典。
   ```sh
   S=/skills/weekly-skill
   cd /app/work
   python3 -B "$S/profile_data.py" /input/data.csv prof --task /input/task.md
   ```
   也可以 `--task "题面摘要"` 直接传文本；SQLite 加 `--table 表名` 或单条只读 `--sql "SELECT ..."`；可加 `--group 列 --id 列` 指定。`prof/recommend.md` 给出候选图型、理由、**不推荐的图型及原因**，`prof/panels_config.json`、`heatmap_config.json`、`scatter_config.json` 是草稿，单位一律写 `REPLACE_ME_UNIT`，必须按字典替换后才能渲染（脚本会拒绝占位单位）。
2. 按下面的决策表选择主图，必要时用多种图互补（例如组间分布用 `panels`，变量关系用 `heatmap`，关键连续关系用带趋势的 `scatter`），不要用一张图回答所有问题。
3. 复制 `examples/` 中对应配置或修改 `prof/` 草稿：核对 `source`/表名/版本、`groups` 顺序、`label`/`unit`、缺失码、物理界限 `min`/`max`、`dedup` 策略、尺寸与 `dpi`。配置写 `REPLACE_ME` 会被拒绝。
4. 渲染到**新目录**，再运行同名 `verify_*` 独立核验；失败就修配置或数据口径，不绕过核验。回读 `figure.png` 与 `gray.png`，检查遮挡、刻度、图例、单位、特殊字符和灰度可辨性。
5. 把图件、配置、图注、`rows.json`、`mapping.json` 等放到 `/app/output`，按 `output_contract` 写 `result.json`（保留 `case_id` 与全部原始字段，不编造字段或结果）。

| 科研问题 | 入口与配置 | 能力与默认 | 校验与关键产物 |
|---|---|---|---|
| 多个测量在 2–12 组间的分布比较（宽表多面板） | `panels.py <csv\|db> panels_config.json <out>`；示例 `examples/panels_config.json` | 1–16 个测量各自成面板，A/B/…编号；每组点+中位数+Q1–Q3；`show_box: true` 叠加 Tukey 箱线（须工单明确要求或确有需要）；每面板可 `scale: linear\|log`；组色+不同 marker | `verify_panels.py` 逐点、逐组复算位置/分位数/箱线须/须帽/图注 n/字体/哈希；`rows.json`、`mapping.json`、`figure.pdf/svg/png/gray.png`、`caption.txt` |
| 多个数值变量的相关结构、共线性、关联概览 | `heatmap.py <csv\|db> heatmap_config.json <out>`；示例 `examples/heatmap_config.json` | 2–26 个变量；成对完整 Pearson r + Fisher z 95% CI + 双侧 p + Holm 校正；Spearman rho/p/Holm；固定 −1..+1 色标；默认下三角含对角线、每格带符号数值；缺测/常量格显示 `n/a`；`|r−rho|>0.15` 或 `n<10` 打黑点标记（`warnings` 记录） | `verify_heatmap.py` 从源数据独立重算全部相关、CI、p、Holm、CSV、SVG 每格四角/填充/文字/色标/标记；`correlations.csv`、`mapping.json`、`rows.json`、图件与图注 |
| 两个连续变量的关系、分组差异与线性趋势 | `scatter.py <csv\|db> scatter_config.json <out>`；示例 `examples/scatter_config.json` | x/y 可 `linear\|log`；可选 1–8 组（颜色+形状+直接标签）；`trend: "ols"` 在**绘图尺度**拟合（log 轴时对 log10 值），给斜率 95% CI、R²、Pearson r、p、n，画均值响应 95% CI 带；`none` 只画描述散点 | `verify_scatter.py` 独立重算 OLS 与 80 点趋势网格、核对 SVG 点位/趋势线/CI 带、图注统计量、字体/哈希；`mapping.json`、`rows.json`、图件与图注 |
| 单面板 ≤5 组的快速比较，或旧 `figure.json` 兼容 | `draw.py <csv\|db> figure.json <out>` → `verify.py` | 仅线性轴；compare 为组内横向排点+中位数+IQR；scatter 为逐点散点；保留旧示例 `example.csv`/`figure.json` | 与原版相同的 `rows.json`/`mapping.json`/`run.json` 与 10 项核验（见 `references/benchmark.md`） |

### 最小调用示例（合成 demo，不是平台正式案例）

```sh
S=/skills/weekly-skill
cd /app/work
# 1) 多面板分布（含 Tukey 箱线叠加）
python3 -B "$S/panels.py" "$S/examples/demo_wide.csv" "$S/examples/panels_config.json" out_panels
python3 -B "$S/verify_panels.py" "$S/examples/demo_wide.csv" out_panels
# 2) 相关热图
python3 -B "$S/heatmap.py" "$S/examples/demo_wide.csv" "$S/examples/heatmap_config.json" out_heat
python3 -B "$S/verify_heatmap.py" "$S/examples/demo_wide.csv" out_heat
# 3) 散点 + OLS 趋势
python3 -B "$S/scatter.py" "$S/examples/demo_xy.csv" "$S/examples/scatter_config.json" out_scatter
python3 -B "$S/verify_scatter.py" "$S/examples/demo_xy.csv" out_scatter
# 4) 旧版单面板兼容
python3 -B "$S/draw.py" "$S/example.csv" "$S/figure.json" out_compare
python3 -B "$S/verify.py" "$S/example.csv" out_compare
```

所有脚本都要求输出目录为**新建或空目录**，不会覆盖已有结果；`-B` 避免写入 `__pycache__`。SQLite 输入在配置中加 `"table": "表名"`，或加单条只读 `"sql": "SELECT ..."`（禁止分号、注释和多语句；只接受 SELECT/WITH）。

## 数据先于图

- 清点每个文件的哈希、版本、字段、行粒度和单位。SQLite 用只读连接检查 `sqlite_master`、`PRAGMA table_info`、真实存储类型、空值、唯一键和连接基数，保存 SQL、行数及失败信息。核对 CSV 与库表的版本、类别、量纲和逐键差异；两份等价快照不能相加。若没有稳定主键，生成源文件加原始记录号，声明仅用于定位，不能凭相同特征断言重复。
- 明确样本、批次、技术重复、时间点和配对关系。先按字典解析缺失、未检测、低于阈值、真零和异常码。默认缺失码为 `""`, `NA`, `N/A`, `NaN`, `nan`, `null`, `NULL`, `?`, `--`, `#N/A`, `#ERR`, `missing`；配置里的 `missing` 会**替换**默认码表（空串始终包含），要保留默认码时请显式补全。未列入码表且无法解析为数值的单元格记为 `parse`，非有限数记 `nonfinite`（不静默丢弃或当 0）。
- 按绘图必需字段取有效行，报告原始 n、排除原因、分组有效 n、单位变换和每行去向。**不填补、不删除分布极值**；物理有效界限用 `min`/`max`，`status` 记为 `below_min`/`above_max`；对数轴非正值记为 `nonpositive_log` 并排除；分组不在 `groups` 中记为 `unmapped_group`；所有测量都无效的整行记为 `no_valid_measure`。极端值若被保留会打 `IQR_keep` 旗标，图注明确说明。
- 重复记录三选一：`review`（全部保留，重复行记 `duplicate_row_review`，图注说明保留数）、`equal_first`（仅当整行所有字段完全一致时排除后出现的副本，记 `duplicate_equal_first`，图注说明排除数）、`none`（不处理）。逐键冲突、同 ID 不同值不能在 `equal_first` 中静默折叠，需隔离或人工复核。
- 跨表合并、长表转宽、复合主键、日期和混合单位先在适配脚本中规范化并保存反查表；不要把分类代码当连续剂量，不要静默改口径。字典不明、计数口径不一、单位不可比时暂停相关转换，标注限制并交付仍可验证的部分。

## 按科研问题决定编码

| 目的 | 图型和映射 | 需要避免 |
|---|---|---|
| 组间比较、分布 | 共用数值轴，原始点+中位数+Q1–Q3；工单要求箱线图时用 `show_box: true` 的 Tukey 箱线（须到 1.5 IQR 内最远观测，不是模型边界）；密集时分面、标 n | 无序类别连线、只给均值柱、用面积或角度夸大差异、把 IQR 误写成 CI 或 SD |
| 两个连续量 | x、y 用位置；类别同时用点形和颜色并加直接标签；严重重叠用透明度或明示计数的分箱 | 按文件行序连线、由相关声称因果、截断基线不说明 |
| 多变量相关 | 固定 −1..+1 色标、每格带符号数值、缺测/常量明确 `n/a`、下三角保留全部唯一对；对非线性/小样本打点提示并同时给 Spearman rho | 按面板暗换色域、只靠颜色不标数值、用 Pearson 掩盖非线性而只宣称线性 |
| 连续关系与趋势 | x/y 位置；对数轴注明 log10 与单位；`trend="ols"` 时给出斜率、95% CI、R²、r、p、n，并说明阴影带是均值响应 95% CI 而非预测区间 | 双轴伪相关、对数轴上直接对原始值线性拟合（本工具在绘图尺度拟合并明确单位）、把均值 CI 说成个体预测区间 |
| 构成和计数 | 同分母用百分比堆积或点图，注明分母和舍入差；绝对计数柱从零起 | 饼图比较近似比例、无分母的百分比 |

`profile_data.py` 的推荐不是命令：核对数据字典、`task.md` 的指标/单位/分组/图型要求后再采用；若任务明确要求某图型，以工单为准，同时可在报告或图注说明替代图的误读风险。

## 统计口径与符号

- 先问清是原始值、均值、中位数还是模型估计。独立性由设计支持；配对按真实 ID 对齐。描述图的 IQR 不是 SEM、SD 或 95% CI。原始值很少时优先逐点展示；四分位不稳定时注明或移除；仅有汇总值不能伪造散点。
- 均值区间仅在条件适合时按独立样本 t 分位数乘样本 SD/√n 构造；配对差异用完整对的差值；偏态或聚类需选符合目标参数与抽样单位的算法。记录缺失机制、变换、方法、随机种子和适用范围。
- `heatmap.py`：Pearson r 按成对完整观测计算，Fisher z 变换给近似 95% CI（小样本/强相关为近似）；双侧 p 用 t 分布，p 值用有效数字保存；Holm 校正按全部可检验变量对为比较族；Spearman rho 使用平均秩，p 用 t 近似；`|r−rho|>0.15` 或 `n<10` 仅表示需要查看非线性/小样本，不等于显著或因果。仅作描述时不添加星号或因果结论。
- `scatter.py`：`trend="ols"` 只拟合一个 x 对一个 y 的线性模型；`xscale/yscale="log"` 时对 log10 后的值拟合，斜率单位是“y 单位 / log10(x 单位)”或对应组合，图注会写出。斜率 95% CI 用 t 分位数与残差标准误；均值响应带对应拟合均值不确定性，**不是预测区间**。明显非线性、异常点、聚类或非独立观测时应改用更合适的模型或仅作描述。`trend="none"` 不画趋势、不做推断。
- 若工单要求显著性，先核对分布、方差、设计及多重比较，保留检验统计量、自由度、原始及校正 p、比较族和方向；标记只能指向真实比较并解释阈值。描述任务不添加星号、回归或推断性结论。

## 配置字段速查

公共字段：`source`（数据来源与版本说明，写入图注）、`title`（中性短标题）、`kind`（`panels`/`heatmap`/`scatter`/旧版 `compare`/`scatter`）、`missing`（补充缺失码）、`dedup`（`review`/`equal_first`/`none`）、`width_mm`、`height_mm`、`dpi`（必须 ≥300）、`font`（可选，未给时按文字自动解析字体）；SQLite 加 `table` 或 `sql`。

- `panels`：`id`（可空）、`group`、`groups`（2–12 个，顺序即绘图顺序）、`measures`（1–16 项，每项 `name`/`label`/`unit` 必填，可选 `min`/`max`/`scale: linear\|log`）、`ncols`（可选 1–5）、`show_box`（布尔，默认 `false`）、`height_mm`（默认按行数计算，65–300）、`width_mm`（≥75）。面板数 >16 时改写为热图或拆分图；每组 n=0 时该组显示 `n=0`，整面板无有效值会写出 `No valid observations` 并标记。
- `heatmap`：`measures`（2–26 个数值列名）、`labels`（变量名→显示标签）、`layout`（`lower` 默认或 `full`）、`method`（`pearson`）、`secondary`（`spearman`）、`annotate`（是否格内写字，默认 true）、`min_n`（默认 3；低于此或常量显示 `n/a`）。
- `scatter`：`id`（可空）、`group`（可空；有分组时 `groups` 1–8 个）、`x`、`xlabel`、`xunit`、`xscale`、`y`、`ylabel`、`yunit`、`yscale`、可选 `xmin`/`xmax`/`ymin`/`ymax`（物理有效界限，非坐标轴显示范围）、`trend`（`none`/`ols`）。无分组时写 `"group": null, "groups": ["All observations"]`。单组时没有组间灰度对比，仍记录无障碍说明。
- 旧版 `draw.py`：`figure.json` 字段见 `example.csv`/`figure.json` 与下文；仅线性轴、最多 5 组。新任务优先用 `panels`/`heatmap`/`scatter`，它们支持 SQLite、宽表、多面板、对数轴与趋势核验。

所有脚本均可用 `python3 -B` 运行；`python3 -B "$S/scripts/bench.py"` 与 `scripts/bench_v3.py` 为离线对照，不调用模型。

## 实际调用与依赖

脚本、样式、合成样例均为原创。Python 3.10+、Matplotlib 3.8+、NumPy 1.24+、Pillow 10+；不依赖 SciPy、pandas 或联网。当前验证环境 Python 3.12.11、Matplotlib 3.11.0、NumPy 1.26.4、Pillow 10.4.0；旧版另在 3.12.14/3.10.7 验证。可在本地 `python -m pip install matplotlib==3.10.7 numpy==2.3.5 Pillow==13.0.0` 安装；Harbor 先核对预装版本，优先离线运行，不依赖私人字体或联网。

字体：优先使用配置 `font`；未指定时按所需字符（含中文）自动解析本机可用字体（如 DejaVu Sans、Noto Sans CJK、WenQuanYi Zen Hei）。找不到覆盖全部字符的字体时停止并报告缺字，不用方框交付。PDF 用 TrueType 嵌入（校验含 `/FontFile2`、无 `/Type3`）；SVG 文字转路径（不可直接文本编辑，如需可编辑版本另交保留文字的版本或源代码）；PNG 与灰度 `gray.png` 按 `dpi` 导出。默认色板为 Okabe–Ito 色盲友好序列，并同时用不同 marker 形状与直接标签做冗余编码；`accessibility.json` 记录灰度亮度差与色觉模拟诊断（仅近似诊断，不是知觉认证）。

旧版 `draw.py` 调用：

```sh
python3 -B "$S/draw.py" "$S/example.csv" "$S/figure.json" demo
python3 -B "$S/verify.py" "$S/example.csv" demo
```

`figure.json` 的 `source` 填文件/表名与字典定位，`title` 为中性标题；CSV 默认 `utf-8-sig` 与逗号，支持 `encoding`/`delimiter`；`id` 是记录键，`group`/`groups` 指明分组及顺序，`y`/`ylabel`/`yunit` 指向值、标目和单位，scatter 还需 `x`/`xlabel`/`xunit`。旧版只用线性轴、最多 5 组；复杂布局改用上述新脚本或自写适配。

## 验收与交付

1. **尺寸与字体**：以目标刊物毫米尺寸为准；示例单栏 89 mm、双栏 183 mm、450 dpi、正文至少 8 pt，线宽和字号按工单重算。不要放大低分辨率位图冒充合格。检查实际字体嵌入许可；标题过长、图例碰撞或缺字时改布局重新渲染，不缩小字号硬塞。`verify_*` 会复算 PNG dpi/尺寸、画布 viewBox、PDF 字体标记。
2. **可复核产物**：`rows.json` 按 1 起始数据记录号保存每行 `keep/exclude`、`reasons`、`flags`、每个测量/坐标的原值与 `status`/`value`；`mapping.json` 保存分组/色形/坐标范围/绘图区/成员/统计量/箱线或趋势明细；`figure.json` 保存最终生效配置；`run.json` 保存输入/产物 sha256；热图另有 `correlations.csv`；所有新脚本输出 `accessibility.json` 与 `summary.json`，并把渲染/校验脚本副本写入输出目录，便于脱离原包复核。
3. **独立核验**：`verify_panels.py`/`verify_heatmap.py`/`verify_scatter.py` 从原始数据重新清洗、重算分位数/相关/CI/p/Holm/OLS/趋势网格，读回 SVG 核对每个点、每个箱线四角与须帽、每个热图格四角/填充/文字/标记/色标、每条趋势线与 CI 带、图注统计量、字体、PNG 与哈希。清洗规则与绘图共享，须独立对照字典抽查原行；SVG 核验只适用于本工具原始输出，不可在改版后照抄通过结果；不要只靠文件哈希充当几何核验。
4. **回读与交付**：回读最终 `figure.png` 与 `gray.png`，逐一查看最小/最大值、相同坐标、离群值、各系列首尾、图例、须/误差线、单位、刻度和特殊字符；在目标栏宽及灰度下检查遮挡与密度。检查图注能独立说明对象、单位、n、排除、重复处理、方法、区间含义和限制。将图件、图注、代码、配置、数据来源、日志和工单指定附件保存到 `/app/output`；`result.json` 原样保留 `case_id` 与 `output_contract` 全部字段、类型和路径，可编辑图件另附真实渲染预览。**失败时保存真实错误、退出状态、剩余未完成范围，绝不将部分成果标作完整，也不编造平台分数。**

## 边界与失败处理

- `panels`：组数 2–12、测量 1–16，超限直接报错，需拆分图或改用热图；`height_mm` 65–300，`dpi≥300`。对数面板只接受正值，非正值排除并在 `rows.json` 记 `nonpositive_log`；箱线须仅到 1.5 IQR 内实际观测，不画模型置信区间。
- `heatmap`：变量 2–26；成对完整观测，某格 n<`min_n` 或任一变量在该对中为常量时显示 `n/a`；Pearson p/CI 依赖近似假设，强非线性或分层数据应同时看 Spearman、散点和原始分布；相关性不等于因果。全常量或无有效变量对时会报错或输出 `unsupported`，需改写分析。
- `scatter`：分组 1–8；`trend="ols"` 仅单预测变量、绘图尺度线性模型；n<3、x 无变异或 y 无变异时趋势标 `not estimable` 并在图注说明；log 轴对非正值排除并计数；均值响应 CI 不是预测区间，不能外推到观测范围外。
- `profile_data.py` 推荐基于列类型、唯一值、列名关键词和 `task.md` 关键词；表头语义不明、分组/目标列选错或任务要求未覆盖时，必须手动改配置或写适配，不要盲目采用草稿。草稿 `REPLACE_ME_UNIT` 未替换时渲染脚本会拒绝。
- 通用：不填补缺失、不删极值、不伪造数据；多表/多版本、复合键、日期时区、配对/重复测量、生存/时间序列、混合单位等情况超出随附模板时，写任务专用适配并保留反查表和证据。遇到未知异常先保留真实错误，再交付已验证部分与未完成清单。

## 使用增益与对照证据

`references/benchmark.md` 记录两套可复跑的机械对照（均 0 次模型调用，合成样本与平台正式案例无关）：

- 旧版对照 `scripts/bench.py`：基线 3/34，本 Skill **34/34**（example 9/9、compare150 9/9、scatter80 8/8、SQLite 分支适用项全过且与 CSV 逐字节一致）。
- v3 对照 `scripts/bench_v3.py`：三个合成样本（92 行宽表含缺失/非法/越界/重复/日志非正、71 行 8 变量含常量与非线性、121 行对数 x+OLS 含异常/重复）加 SQLite 一致性、Tukey 箱线核验、`profile_data` 推荐与占位符守卫、四类 SVG 篡改检测，共 39 项；基线 3/39，本 Skill **39/39**。结果见 `assets/bench_v3_report.json`。
- 真实 UCI 复跑 `scripts/real_check.py`：对公开 Iris(150)、Wine(178)、Concrete(1030) 快照跑通 4 面板、13 面板、相关热图、对数轴 OLS 散点与 SQLite 同数据一致性，5 条管线全部通过独立核验；见 `assets/real_check_report.json` 与 `references/benchmark.md`。这些是自备公开数据验证，不是平台正式案例，也不声称任何平台得分；平台增益由统一对照决定。

复跑命令：

```sh
python3 -B scripts/bench.py --out _bench
python3 -B scripts/bench_v3.py --out _bench_v3
python3 -B scripts/real_check.py --raw-dir <UCI raw dir> --out _real_check
```

## 示例（合成数据，仅演示接口）

`examples/demo_wide.csv` 有 24 行、3 组、4 个形态测量（`Control`/`Low`/`High`），无注入缺陷，用于演示 `panels`（含 Tukey 箱线叠加）、`heatmap` 与 `profile_data`；`examples/demo_xy.csv` 有 30 行连续 x/y，用于演示 `scatter+ols`。旧版 `example.csv` 的合成字典中 `specimen` 为独立记录，`batch` 为无序处理组，`time` 为小时，`depth` 为非负毫米；比较各组观测分布，不估计时间效应。第 19 行重复第 18 行，第 20 行漏录，第 21 行越物理界限。预期 21 行纳入 18 点，每组 6 点；Control 排序为 3.1、3.7、4.0、4.3、4.4、4.5，线性插值 Q1=3.775、中位数=4.15、Q3=4.375 mm；SVG 位置误差必须小于 0.002 pt。合成数据仅演示接口，不是平台结果。