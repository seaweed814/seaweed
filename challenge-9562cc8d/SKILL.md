---
name: source-linked-figures
description: 从真实科研表格或 SQLite 生成具有源行对应关系的可投稿图、图注、代码与核验/交付记录。自动发现 case.json/task.md 与数据文件，支持无表头 UCI 数据、长表头修复、SQLite 主表自动选择与说明表跳过；支持多面板分布（中位数 IQR、mean±SD、mean±SEM、mean±95%CI，可选 Welch/Holm、Tukey 箱线、log 轴）、零基线均值柱（SD/SEM/CI95 误差线+原始点+n）、相关热图、带 OLS 趋势的散点。caption.txt/caption.md 与 summary/missing_zero_tracking 记录缺失与真实零，render_verified.py 单命令渲染并独立 verify，strict contract.py/deliver.py 校验 result.json。
---

# 源数据到发表图件：契约—清点—整理—成图—核验—交付

## 0. 先读工单并锁定交付契约

实际输入是 `/input/case.json`、`task.md`、数据/字典及可见资源（可能是 `/input` 目录，也可能只给文件路径）；不按题名猜数据，不使用网络同名版本。开工：

1. **首选快速路径**：`profile_data.py /input work/prof` 会扫描目录，读取 `case.json`/`task.md` 声明，自动在 CSV/TSV/SQLite 中选择数据源（`data`/`data_file`/`datasets`/`tables` 路径、`table`/`table_name`、`columns`、`group_key`/`id_key`、`case_id`/`caseId` 等提示），解析无表头 UCI Iris/Wine/Concrete、未加引号长表头、SQLite `notes/readme/provenance/...` 说明表跳过、`c0..` 占位列按 UCI 形态恢复标准列名，并生成 `profile.json`、`recommend.md` 与 `panels_config.json`/`heatmap_config.json`/`scatter_config.json`/`bars_config.json` 草稿。文件只有 1 个时可直接传文件路径，同目录的 `case.json`/`task.md` 仍会被读取。
   ```sh
   S=/skills/weekly-skill
   mkdir -p /app/work && cd /app/work
   python3 -B "$S/profile_data.py" /input prof
   ```
   输入异常/多表/多文件语义不明时，再以 `inventory.py` 只读清点文件哈希、表/列/行数、契约字段和 `task.md` 预览作补充；它不是默认必经步骤。
2. **锁定输出契约**：读取 `case.json` 的 `case_id`/`caseId` 与 `output_contract`（支持字段名列表、`required_fields`、JSON Schema `properties/required`、`required_files`）。`contract.py` 为**严格校验**：必需字段缺失、`null`/空字符串/空列表/空对象、类型不符、NaN/Infinity、列出文件不存在都是 error；仅 `missing_information/warnings/limitations/uncertainties/notes` 等“无未决项”字段允许空列表并记 warning。`--scaffold` 只用于调试，产物永远不能通过 strict 检查；`deliver.py` 也不会自动生成空占位。查看已有结果：
   ```sh
   python3 -B "$S/contract.py" /input/case.json /app/output/result.json --output-dir /app/output --report contract_report.json
   ```
3. 明确工单要求的图型、分组顺序、单位、精度、文件名、JSON 字段/类型和必需附件；有歧义以实际 `case.json`/`task.md` 为准。只在 `/app/work` 的副本上工作，正式结果放 `/app/output`。必须真实运行脚本，不能用建议或描述代替图件。预算 64 次请求/900 秒：先出可用真实图与部分结果，再补齐交付和契约。

随附模板覆盖：多面板组间分布（1–16 面板、2–12 组）、零基线均值柱（2–30 类，task 明确要求分组均值柱时首选）、相关热图（2–26 变量）、连续 x–y 关系散点（可选分组与 OLS 趋势）、旧版单面板 compare/scatter。工单要求其他图型或特殊布局时，写任务专用脚本并实际运行，沿用源行映射、图注同源和独立核验原则；不能为套模板改变问题。

## 1. 推荐工作流（一次完整出图）

1. **输入发现与画像**：运行 `profile_data.py`（目录或文件路径均可），查看 `prof/profile.json` 的 `discovery`（选中的源、表、列、跳过候选及原因）、`meta`（`columns_source`/`header_repaired`/`sqlite_auto_table`/`columns_auto_catalog`）和 `recommend.md`。草稿是建议不是命令；task 明确要求其他图型/分组/单位时改配置。列名括号/后缀、UCI 标准列名和 task 显式文本会填单位；未知单位保留 `REPLACE_ME_UNIT` 并在渲染时被拒绝；UCI Wine 原始数据未逐列声明量纲，草稿用 `unitless` 并写警告（task/字典有单位则替换）。
2. **表格准备（仅当长表/日期/列名需要时）**：`prep.py` 做无损准备并保留 JSON/Markdown 记录，不填补缺失、不聚合、不删行：
   - `--rename 旧=新`（可重复）或 `--rename-json {"旧":"新"}` 统一列名；
   - `--long id=id,group=group,measure=measure,value=value` 长表转宽，`--long-keep COL`（可重复）保留按 key 恒定的列；`(key, measure)` 重复直接报错；
   - `--date COL` 生成 `<col>_days`（从该列最早时间起算，带时区转 UTC）；原始列保留。
   ```sh
   python3 -B "$S/prep.py" /input/long.csv prep/wide.csv \
     --rename 样本=id --rename 组别=group --rename 指标=measure --rename 数值=value --rename 日期=date \
     --long id=id,group=group,measure=measure,value=value --long-keep date --date date
   ```
3. **核对配置并单命令渲染+核验**：修改 `prof/*_config.json`（`source`/表名、`groups` 顺序、单位、缺失码、物理界限、`dedup`、尺寸/`dpi`、是否箱线/误差线/显著性），用 `render_verified.py` 一次完成“渲染 → 独立 verify”，并生成 `verification.log`/`verification.json`，把两者 sha256 追加到 `run.json.files`。失败即非零退出，按日志修口径/配置/数据，不绕过核验。
   ```sh
   python3 -B "$S/render_verified.py" panels /input/data.csv prof/panels_config.json render_panels
   # SQLite/特殊输入：render_verified.py scatter /input/wine.sqlite prof/scatter_config.json render_scatter --table wine
   # 最多 30 类的分组均值柱（如按龄期）：render_verified.py bars /input/data.csv prof/bars_config.json render_bars
   # 也可分步：python3 -B "$S/panels.py" ... out && python3 -B "$S/verify_panels.py" ... out
   ```
4. **回读成图**：查看 `figure.png` 与 `gray.png`，核对遮挡、刻度、图例、单位、轴标、误差线/箱线/显著性括号、特殊字符与灰度可辨性；`caption.txt`（同内容 `caption.md`）应逐面板/逐组给 n、区间定义、排除原因和 value accounting（实测零保留、空/缺失不补零）。脚本自动拒绝文本越界/碰撞、占位单位、未覆盖字形。
5. **交付并严格校验**：`deliver.py` 把真实产物复制到 `/app/output`，生成逐文件 sha256 的 `delivery_manifest.json`；从实际 `summary.json`/`mapping.json`/`run.json`/`verification.json` 自动填充可证明字段（`case_id`、`status`、`summary`、`caption`、`figure`/`figures`/`figure_paths`、`chart`/`chart_type`、`sources`、`verification`、`change_records`、`cleaning_rules`、`rules`、`warnings`、`missing_information` 等），**不会为缺失字段造空占位**；最后调用 strict `contract.py`，缺字段即非零退出并列出。
   ```sh
   python3 -B "$S/deliver.py" --case /input/case.json --output-dir /app/output \
     --stage render_panels=. --file "$S"/panels.py=code/panels.py
   ```
   `--stage SRC_DIR[=DEST]` 可多次（`DEST=.` 平铺根目录）；`--file SRC[=DEST]` 交付代码/配置；`--set key=JSON或字符串` 手工补契约额外字段；未传 `--status` 时默认 `success`，task.md 若要求其他字面量（如 `complete`/`partial`/`failed`）用 `--status` 显式覆盖；重跑同一输出目录对已存在产物加 `--force`。已有非空字段保留；自动填不了的字段按 `contract_report.json` 补真实内容，绝不编造。
6. 回读 `/app/output/result.json`、`contract_report.json`、`caption.md` 与最终图件；失败时保留真实错误、退出状态和未完成范围，绝不把部分成果标作完整，也不编造平台分数。

## 2. 图型入口与校验产物

| 科研问题 | 入口与配置 | 能力与默认 | 独立校验与关键产物 |
|---|---|---|---|
| 多测量在 2–12 组间分布比较 | `panels.py <csv\|db> cfg.json <out>`；`examples/panels_config.json` | 1–16 面板，A/B/…编号；默认 `summary: median_iqr`：逐点+中位数+Q1–Q3；可选 `mean_sd`（mean±1 样本 SD）、`mean_sem`（mean±1 标准误）、`mean_ci95`（mean±t·SE 的 95%CI）；`show_box: true` 叠加 Tukey 箱线；`scale: linear\|log`；`sig: welch` 可选两两双侧 Welch t 检验+面板内 Holm 校正，`show_sig: true` 绘制显著括号 | `verify_panels.py` 逐点/逐组独立复算位置、分位数、箱线须与须帽、均值/SD/SE/t 临界值/区间、Welch 统计量/Holm/Cohen's d、括号路径与星号字形、图注、字体与哈希；`rows.json`、`mapping.json`、`comparisons.csv`（启用 welch 时）、`figure.pdf/svg/png/gray.png`、`caption.txt`、`caption.md`、`missing_zero_tracking`（summary） |
| 2–30 类分组均值比较（如按龄期的强度均值） | `bars.py <csv\|db> cfg.json <out>`；`render_verified.py bars ...`；草稿 `bars_config.json` | 柱从 0 起；`error: sd\|sem\|ci95\|none` 明确定义误差线；n=1 不画误差线；原始点固定偏移叠加不参与统计；每类 `n=` 标注；支持 2–30 类，适合超过 panels 12 组上限的显式柱图任务 | `verify_bars.py` 独立重算每类 n/均值/SD/SE/t 临界值与区间，逐柱核对 SVG 矩形/误差线/须帽像素边界、点不越柱槽、图注定义与 Value accounting、PNG dpi/灰度、PDF 字体内嵌与文件哈希；`mapping.json`、`rows.json`、图注 |
| 多变量相关结构/共线性概览 | `heatmap.py <csv\|db> cfg.json <out>`；`examples/heatmap_config.json` | 2–26 变量；成对完整 Pearson r + Fisher z 95%CI + 双侧 p + Holm；Spearman rho/p/Holm；固定 −1..+1 色标；下三角含对角线、格内带符号数值；缺测/常量 `n/a`；`|r−rho|>0.15` 或 `n<10` 黑点标记 | `verify_heatmap.py` 从源数据重算全部统计、CSV、SVG 每格四角/填充/文字/色标/标记；`correlations.csv`、`mapping.json`、`rows.json`、图件与图注 |
| 两个连续变量关系与线性趋势 | `scatter.py <csv\|db> cfg.json <out>`（推荐用 `render_verified.py scatter ...`） | x/y 可 `linear\|log`；可选 1–8 组（颜色+形状+直接标签）；`trend:"ols"` 在绘图尺度拟合，给斜率 95%CI、R²、r、p、n 与均值响应 95%CI 带；`none` 仅描述散点 | `verify_scatter.py` 重算 OLS/80 点趋势网格、核对 SVG 点位/线/带、图注、字体、哈希 |
| 单面板 ≤5 组快速比较/旧兼容 | `draw.py <csv\|db> figure.json <out>` → `verify.py` | 仅线性轴；compare 为横向点+中位数+IQR；scatter 为逐点散点；保留 `example.csv`/`figure.json` | 原版 `rows.json`/`mapping.json`/`run.json` 与 10 项旧核验 |

### 最小调用示例（合成 demo，非平台案例）

```sh
S=/skills/weekly-skill
cd /app/work
# 契约/清点（示例用 demo 目录替代 /input）
python3 -B "$S/inventory.py" "$S/examples" --out inv
# 1) 多面板分布（含 Tukey 箱线叠加；单命令渲染+独立核验）
python3 -B "$S/render_verified.py" panels "$S/examples/demo_wide.csv" "$S/examples/panels_config.json" out_panels
# 2) 相关热图
python3 -B "$S/render_verified.py" heatmap "$S/examples/demo_wide.csv" "$S/examples/heatmap_config.json" out_heat
# 3) 散点 + OLS 趋势
python3 -B "$S/render_verified.py" scatter "$S/examples/demo_xy.csv" "$S/examples/scatter_config.json" out_scatter
# 4) 旧版单面板兼容
python3 -B "$S/render_verified.py" legacy "$S/example.csv" "$S/figure.json" out_compare
# 5) 目录输入自动发现 + 草稿（/input 可换为 case 目录）
python3 -B "$S/profile_data.py" "$S/examples" work_prof
```

所有脚本用 `python3 -B`，输出目录要求新建或空目录，不覆盖已有结果。SQLite 输入在配置加 `"table"` 或只读 `"sql"`（只接受单条 SELECT/WITH，禁止分号/注释/多语句）。

## 3. 数据先于图：清洗、重复与统计口径

- 先确认样本、批次、技术重复、时间点、配对关系与列口径。先按字典解析缺失、未检出、低于阈值、真零和异常码。默认缺失码：`""`, `NA`, `N/A`, `NaN`, `nan`, `null`, `NULL`, `?`, `--`, `#N/A`, `#ERR`, `missing`；配置 `missing` 会**替换**默认码表（空串始终包含），要保留默认码请显式补全。未列入码表且非数值记 `parse`；非有限数记 `nonfinite`，不静默当 0。
- 按绘图必需字段取有效行，报告原始 n、排除原因、分组有效 n、单位变换和每行去向。**不填补、不删分布极值**；物理界限用 `min`/`max`，越界记 `below_min`/`above_max`；log 轴非正值记 `nonpositive_log` 并排除；未映射组记 `unmapped_group`；全部测量无效记 `no_valid_measure`；保留的 IQR 极端值记 `IQR_keep` 并在图注说明。
- 重复记录三选一：`review`（全部保留并记 `duplicate_row_review`，图注说明保留数）、`equal_first`（整行所有字段完全一致时只排除后出现的副本并记 `duplicate_equal_first`）、`none`。逐键冲突、同 ID 不同值不能静默折叠。
- 描述性分布图默认中位数+IQR；IQR 不是 SEM/SD/95%CI。工单要求误差线时显式选 `summary`：
  - `mean_sd`：均值 ± 1 个样本 SD（n−1 分母）；
  - `mean_sem`：均值 ± 1 个标准误 SE=SD/√n；
  - `mean_ci95`：均值 ± t₀.₉₇₅,n₋₁·SD/√n 的均值 95% 置信区间。
  三种图注都会写明定义及“不是什么”；n=1 的组只画均值点、不画误差线、不参与检验；偏态/聚类/非独立数据不应机械套用均值区间。
- 只有任务要求显著性比较时才设 `sig: "welch"`：对每面板内所有组做两两双侧 Welch t 检验（不假设方差齐，原始值上计算），在面板内可估计的比较族做 Holm 逐步校正；`sig_alpha` 默认 0.05。`comparisons.csv` 与 `mapping.json` 保存 `mean_a/mean_b/mean_diff/se/df/t/p/holm_p/ci_low/ci_high/cohen_d/significant/note`；`show_sig: true` 仅在 `sig:"welch"` 下允许，每面板最多按 Holm p 升序画 6 个显著括号（`* p<0.05, ** p<0.01, *** p<0.001` 基于 Holm p；全部结果仍在 `comparisons.csv`）。配对/重复测量、非独立样本不能用此检验；n<2 的组记 `insufficient_n`；不要对描述性任务添加星号。
- `bars.py`：只用于 task 明确要求“按组/龄期的均值柱状图”的情形（默认 `error` 由题面识别 `sd/sem/ci95`，未写误差线则 `none`）；柱高是算术均值、基线固定 0，误差线是 `±1 样本 SD`、`±1 标准误` 或 `均值 95%CI（t 临界值）`，n=1 无误差线；图注逐类写 `n=` 与 Value accounting；类别排序按数据字典/`categories` 显式给定，不按均值大小重排。超过 30 类或题面要分布比较时改用 `panels`（≤12 组）或分图/热图。
- `heatmap.py`：Pearson r 按成对完整观测，Fisher z 给近似 95%CI，双侧 p 用 t 分布，Holm 按全部可检验变量对为族；Spearman 用平均秩/t 近似；`|r−rho|>0.15` 或 `n<10` 仅提示查看非线性，不是显著或因果。
- `scatter.py`：`trend:"ols"` 只做单 x 对单 y 线性模型；`xscale/yscale="log"` 对 log10 后的值拟合，斜率单位为 y 单位 / log10(x 单位)；斜率 CI 用 t 分位数与残差 SE；均值响应 95%CI 带**不是预测区间**；`trend:"none"` 不做推断。

## 4. 编码、可读性与导出

- 组间比较共用数值轴、逐点展示并给 n；类别同时用 Okabe–Ito 色盲友好颜色 + 不同 marker + 直接标签/图例，不靠颜色单一编码；无序类别不连线、不以面积/角度夸大差异；对数轴明确标 `[log10]` 并说明非正值排除；截断基线必须说明。
- 热图固定 −1..+1 色标、格内数值；缺测/常量 `n/a`；多变量相关不是因果。趋势图注明阴影带是均值响应 CI 而非预测区间。
- 尺寸按目标刊物毫米尺寸（示例单栏 89 mm、双栏 183 mm），`dpi≥300`；字号/线宽/留白/页边在目标栏宽检查，长标题/窄图自动缩短副标题或换行，不压字号硬塞。
- 字体优先配置 `font`；未指定时按所需字符（含中文）解析本机字体（DejaVu Sans、Noto Sans CJK、WenQuanYi Zen Hei 等），找不到覆盖全部字符的字体时停止并报告缺字，不用方框交付。PDF 用 TrueType 嵌入（校验 `/FontFile2` 且无 `/Type3`）；SVG 文字转路径（不可直接文本编辑）；PNG 与灰度 `gray.png` 按 `dpi` 导出。**字体回退/缺字/文本溢出由 `text_collision_check` 与 verify 拦截**。
- `accessibility.json` 记录色觉模拟近似诊断与灰度亮度差，并保留不同 marker/直接标签冗余编码；诊断不是知觉认证。

## 5. 配置字段速查

公共字段：`source`（数据来源与版本，写入图注）、`title`（中性短标题）、`kind`（`panels`/`heatmap`/`scatter`/`bars`/旧 `compare`/`scatter`）、`missing`、`dedup`（`review`/`equal_first`/`none`）、`width_mm`、`height_mm`、`dpi`（≥300）、`font`（可选）；SQLite 加 `table` 或 `sql`。

- `panels`：`id`（可空）、`group`、`groups`（2–12，顺序即绘图顺序）、`measures`（1–16；每项 `name`/`label`/`unit` 必填，可选 `min`/`max`/`scale: linear\|log`）、`ncols`（1–5；默认按数量自动，单面板为 1）、`show_box`（默认 false）、`summary`（`median_iqr` 默认、`mean_sd`、`mean_sem`、`mean_ci95`）、`sig`（`none` 默认、`welch`）、`show_sig`（默认 false，需 `sig:"welch"`）、`sig_alpha`（默认 0.05）、`height_mm`（默认按行数，65–300）、`width_mm`（≥75）。组数/测量数超限报错，需拆分或改热图。
- `bars`：`x`（分组列）、`y`（均值列）、`categories`（2–30 个显式类别，顺序即绘图顺序）、`xlabel`/`xunit`、`ylabel`/`yunit`（必填，占位单位拒绝渲染）、`error`（`sd`/`sem`/`ci95`/`none`）、`show_points`（默认 true）、`show_n`（默认 true）、`width_mm`≥75、`height_mm` 65–300、`dpi`≥300；`id` 可空。
- `heatmap`：`measures`（2–26 数值列）、`labels`、`layout`（`lower` 默认/`full`）、`method`（`pearson`）、`secondary`（`spearman`）、`annotate`（默认 true）、`min_n`（默认 3，低于或常量显示 `n/a`）。
- `scatter`：`id`（可空）、`group`（可空；分组时 `groups` 1–8）、`x`/`xlabel`/`xunit`/`xscale`、`y`/`ylabel`/`yunit`/`yscale`、可选 `xmin`/`xmax`/`ymin`/`ymax`（物理有效界限，非显示范围）、`trend`（`none`/`ols`）。无分组写 `"group": null, "groups": ["All observations"]`。
- 旧版 `figure.json` 字段见 `example.csv`/`figure.json`；仅线性轴、≤5 组。新任务优先用 `panels`/`heatmap`/`scatter`。

## 6. 验收、交付与复现证据

1. **`verify_*` 必须独立通过**：`verify_bars.py` 独立重算每类均值/SD/SE/95%CI 并逐柱核对矩形、误差线、须帽、点槽与图注；`verify_panels.py` 独立重算清洗、分位数、均值区间、Welch/Holm/Cohen's d、括号路径与星号字形数量；`verify_heatmap.py` 独立重算 Pearson/Spearman/Fisher CI/p/Holm 与 91 格几何；`verify_scatter.py` 重算 OLS/趋势带。它们回读 SVG 核对每个点、箱线四角/须帽、误差线/误差帽、均值菱形、显著性括号、热图格、趋势线与 CI 带、图注统计量、字体/导出规格/哈希。SVG 文字已转路径，图注核对用 `caption.txt`；篡改任一几何元素即使同步更新 `run.json` 哈希也应失败。
2. **可复核产物**：`rows.json` 保存每行 1 起始数据记录号的 `keep/exclude`、`reasons`、`flags`、各测量原值/`status`/`value`；`mapping.json` 保存组别/色形/坐标范围/绘图区/统计量/`mean_by_group`/`comparisons`/`drawn_significance`/箱线或趋势明细；`figure.json` 保存最终生效配置；`run.json` 保存输入与产物 sha256（含 `verification.log/json`）；所有新脚本还输出 `accessibility.json`、`summary.json`（含 `chart`、`n_kept_any`/`n_excluded`、`n_zero_values`/`n_missing_values`/`n_invalid_values` 与 `missing_zero_tracking`）、`caption.txt` 与同内容 `caption.md`，并复制渲染/校验脚本副本到输出目录，便于脱离原包复核。`render_verified.py` 的输出目录还含 `verification.json`（状态、返回码、输入/配置哈希、实际命令）。
3. **交付检查**：回读 `figure.png`、`gray.png` 与最终 `result.json`，逐一检查极值、相同坐标、离群值、图例、须/误差线、显著性、单位、刻度和特殊字符；核对图注可独立读懂（对象/单位/n/排除/重复/方法/区间或检验定义/限制）。用 `deliver.py` 打包到 `/app/output` 并读 `contract_report.json`；`contract.py` 报错则修复重跑；`delivery_manifest.json` 可用于核对交付文件哈希。失败/部分完成保留真实错误与未完成范围，绝不编造。
4. **依赖与运行时**：Python 3.10+、Matplotlib 3.8+、NumPy 1.24+、Pillow 10+；不依赖 SciPy、pandas 或联网。当前验证环境 Python 3.12.11 / Matplotlib 3.11.0 / NumPy 1.26.4 / Pillow 10.4.0；旧版另在 3.12.14/3.10.7 验证。可在本地 `python -m pip install matplotlib==3.10.7 numpy==2.3.5 Pillow==13.0.0`；Harbor 优先离线运行。

## 7. 边界与失败处理

- `panels`：组数 2–12、测量 1–16，超限报错；`height_mm` 65–300，`dpi≥300`；log 面板非正值排除并记 `nonpositive_log`；Tukey 箱线须只到 1.5 IQR 内实际观测，不是模型 CI。
- 均值区间（SD/SEM/95%CI）基于独立样本与近似正态/独立假设；n=1 无区间；偏态/聚类/配对/重复测量不适用，需改用配对差或其他方法。Welch 检验需独立观测与近似正态；它不等同于配对 t、Mann–Whitney 或重复测量模型；Holm 校正只在当前面板可估计比较族内进行，跨面板不做联合校正；`show_sig` 每面板仅画前 6 个显著括号，完整结果以 `comparisons.csv` 为准；不显著对仍保留在表和 mapping 中。描述性任务不设 `sig`。
- `bars`：2–30 类；柱必须零基线；`error` 定义写入图注，n=1 不画误差线；只做单列均值描述，不隐式做检验、不加显著性星号；非数值/缺失/越界值按公共清洗规则排除并计数，类别缺失或某类无有效值会报错；不用于无序类别占比（应改堆叠/组成图或表格）或超过 30 类的细粒度时间序列。
- `heatmap`：变量 2–26；成对完整观测；n<`min_n` 或常量显示 `n/a`；相关不等于因果；全常量/无有效变量对会报错或 `unsupported`。
- `scatter`：分组 1–8；OLS 仅单预测变量绘图尺度线性模型；n<3、x 或 y 无变异时趋势标 `not estimable`；log 轴非正排除；均值响应 CI 不是预测区间，不能外推观测范围外。
- `profile_data.py` 的文件识别是确定性适配：SQLite 只读自动选最像数据的主表并跳过 `notes/readme/provenance/metadata/dictionary/schema/...`，声明了 `table`/`data` 则优先声明；CSV 依次尝试 `utf-8-sig/gb18030/latin-1` 与逗号/分号/制表符，跳过空行/注释与行尾空列，未加引号长表头按括号配平合并；仅对公开 UCI Iris(150×5)、Wine(178×14)、Concrete(1030×9/10) 形状自动赋标准列名（并记录原列/来源），其余无表头表给 `col_1..` 并警告，必须用 `--columns` 或 `case.json.columns` 指定。`family=wine` 未声明单位时草稿用 `unitless` 并保留警告，不得声称有物理单位；长表/日期只给提示与 `prep.py` 命令，不自动改变统计口径；语义不明必须人工改配置或写适配。
- `prep.py` 只做无损列名统一、长转宽、日期数值化，不填补/聚合/删行；重复 `(key,measure)` 报错；输出记录源/输出哈希。
- `contract.py`/`deliver.py` 只校验和填可证明字段，不发明科学数值；`--scaffold` 只作调试且不能通过 strict 检查。strict 校验把必需字段的缺失、`null`、空字符串、空列表/空对象、类型错、NaN/Infinity、列出文件不存在都判为 error；仅 `missing_information/warnings/limitations/uncertainties/notes` 等“无未决项”字段允许空列表并记 warning。`deliver.py` 默认状态 `success`，可按 task.md 用 `--status` 覆盖；无法证明的字段不自动填并导致非零退出，需 `--set` 补真实值。
- 通用：不填补缺失、不删极值、不伪造数据；多表/多版本、复合键、日期时区、配对/重复测量、生存/时间序列、混合单位等超出模板时写专用适配并保留反查表与证据。遇到未知异常保留真实错误，交付已验证部分与未完成清单。

## 8. 使用增益与本地对照（不是平台分数）

- `scripts/bench_v5.py`：**8/8** 组可复跑检查（0 模型调用），覆盖 raw 无表头 Iris(150×5) → 草稿 `box_jitter`/`dedup=review`/cm → `render_verified.py` → `caption.md`/`verification.json` → strict list 契约 `deliver.py` → 篡改 PNG 被 verify 拦截；`wine.sqlite` 与 `wine.csv` 同目录时按 `case.json` 选 SQLite 表 `wine`、跳过 `notes`、`c0..c13` 恢复标准列名、13 面板/unitless；官方形态未加引号 Concrete 长表头(1030×10)→括号配平合并、`Sample ID` 作 id、`Age` log10 + OLS 趋势独立核验；合成 12 行缺失/真实零表 → 9 行保留、2 个实测零有效、2 缺失 + 1 无效分别计数并写入图注与 `missing_zero_tracking`；`case.json` `columns`/`group_key` 与 `--columns` 提示、BOM+分号、行尾空列；strict 契约对 `caption:""`/`sources:[]` 拒绝而对 `missing_information:[]` 放行、scaffold 被拒、未知必填字段不自动造占位；CLI 空输出目录守卫和无 task 时 Iris 家族单位识别；官方形态 Concrete 1030×10 的“按龄期均值+SD 误差线+n”柱图任务 → `profile_data.py` 首选 `bars`/`bars_config.json` → 14 柱、n=2…425、零基线、篡改 mapping 被 verify 拦截、strict 契约交付通过。结果见 `assets/bench_v5_report.json`。
- `scripts/bench_v4.py`：当前 v5 代码上仍 **26/26**（mean±SD/SEM/95%CI + Welch/Holm、n=1、log+显著性、三类篡改检测、contract/deliver 边界），见 `assets/bench_v4_report.json`；`scripts/bench_v3.py` 仍 **39/39**；`scripts/bench.py` 仍 **34/34**；见 `assets/bench_v3_report.json`、`assets/bench_report.json`。
- `scripts/real_check.py` / `scripts/real_check_v4.py`：当前 v5 代码上 5 条 UCI 管线（Iris 面板 CSV/SQLite 一致性、Wine 13 面板、Wine 热图、Concrete 对数 x+OLS）及 Iris/Wine 均值 CI + Welch/Holm 交付链全部独立核验通过，见 `assets/real_check_report.json`、`assets/real_check_v4_report.json`。基线为机械模拟的一次性无 Skill 画图；所有合成样本/公开快照不冒充平台案例，平台增益由统一对照决定，不声称任何平台得分。

复跑：

```sh
python3 -B scripts/bench.py --out _bench
python3 -B scripts/bench_v3.py --out _bench_v3
python3 -B scripts/bench_v4.py --out _bench_v4
python3 -B scripts/bench_v5.py --out _bench_v5
python3 -B scripts/real_check.py --raw-dir <UCI raw dir> --out _real_check
python3 -B scripts/real_check_v4.py --raw-dir <UCI raw dir> --out _real_check_v4
```

## 9. 示例（合成数据，仅演示接口）

`examples/demo_wide.csv` 有 24 行、3 组（`Control`/`Low`/`High`）、4 个形态测量，无注入缺陷，用于演示 `panels`（含 Tukey 箱线叠加）、`heatmap` 与 `profile_data`；`examples/demo_xy.csv` 有 30 行连续 x/y，用于 `scatter+ols`。旧版 `example.csv` 的合成字典中 `specimen` 为独立记录、`batch` 为无序处理组、`time` 为小时、`depth` 为非负毫米；比较各组观测分布，不估计时间效应。第 19 行重复第 18 行，第 20 行漏录，第 21 行越物理界限；预期 21 行纳入 18 点、每组 6 点；Control 排序 3.1、3.7、4.0、4.3、4.4、4.5，线性插值 Q1=3.775、中位数=4.15、Q3=4.375 mm；SVG 位置误差必须 <0.002 pt。合成数据仅演示接口，不是平台结果。