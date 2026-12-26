---
name: source-linked-figures
description: 从真实科研表格或 SQLite 生成具有源行对应关系的可投稿图、图注、代码与核验/交付记录。先清点输入与工单契约，支持宽表/长表/中文列/日期整理、多面板分布（中位数 IQR、mean±SD、mean±SEM、mean±95%CI，可选 Welch 检验与 Holm 校正、Tukey 箱线、log 轴）、相关热图、带 OLS 趋势的散点，独立 verify_* 复核每个可见元素，再由 deliver/contract 校验 result.json。
---

# 源数据到发表图件：契约—清点—整理—成图—核验—交付

## 0. 先读工单并锁定交付契约

实际输入是 `/input/case.json`、`task.md`、数据/字典及可见资源，不按题名猜数据，不使用网络同名版本。开工即做三件事：

1. 用 `inventory.py` 只读清点 `/input`：文件哈希/大小、CSV/TSV 列画像（类型猜测、缺失、重复、首行是否数据）、SQLite 全部表/视图/列/行数/样本、`case.json` 的 `case_id`/`output_contract`、`task.md` 预览与列名单位提示，产出 `input_inventory.json` 和 `.md`。
   ```sh
   S=/skills/weekly-skill
   cd /app/work
   python3 -B "$S/inventory.py" /input --out inv
   ```
2. 明确工单要求的图型、分组顺序、单位、精度、文件名、JSON 字段/类型和必需附件。`output_contract` 有歧义时以实际 `case.json` 和 `task.md` 为准。
3. 用 `contract.py` 从 `case.json` 生成**未完成骨架**并随时检查已有 `result.json`：它核对 `case_id`、契约字段存在性/声明类型/枚举、NaN/Infinity、以及结果中相对文件路径是否存在于输出目录（相对路径若只是输入引用则记 warning）。错误必须修，空占位只是 warning，绝不能把骨架当完成稿。
   ```sh
   python3 -B "$S/contract.py" /input/case.json --scaffold work/result_draft.json
   python3 -B "$S/contract.py" /input/case.json /app/output/result.json --output-dir /app/output --report contract_report.json
   ```

在 `/app/work` 只操作副本，正式交付到 `/app/output`。必须实际运行绘图代码，不能用建议、脚本、图像描述代替图件。预算 64 次请求/900 秒：先产出可用真实图件和部分结果，预留末段给渲染、回读、交付与契约检查。

随附模板覆盖：多面板组间分布（1–16 面板、2–12 组）、相关热图（2–26 变量）、连续 x–y 关系散点（可选分组与 OLS 趋势）、旧版单面板 compare/scatter。工单要求其他图型或特殊布局时，写任务专用脚本并实际运行，沿用源行映射、图注同源和独立核验原则；不能为套模板改变问题。

## 1. 推荐工作流（一次完整出图）

1. **契约与清点**：运行 `inventory.py`、`contract.py --scaffold`，阅读 `task.md` 与数据字典；记录单位、分组顺序、分析目的、必须回答的量。
2. **画像与选型**：用 `profile_data.py` 扫描 CSV/SQLite，得到列画像、图型候选、理由、**不推荐图型及原因**和配置草稿。`prof/panels_config.json`、`heatmap_config.json`、`scatter_config.json` 是草稿；列名括号/后缀或 task 文本明确给出单位时会自动填入，否则写 `REPLACE_ME_UNIT`，必须按字典替换（脚本会拒绝占位单位）。长表会给出 `prep.py --long` 提示，日期列会识别为 `datetime` 并提示先转数值。
   ```sh
   python3 -B "$S/profile_data.py" /input/data.csv prof --task /input/task.md
   ```
   可加 `--group 列 --id 列` 指定角色；SQLite 加 `--table 表名` 或单条只读 `--sql "SELECT ..."`。推荐不是命令：表头语义不明、task 明确要求其他图型或分组时，以工单为准。
3. **表格准备（仅在需要时）**：`prep.py` 做无损准备并保留 JSON/Markdown 记录，不填补缺失、不聚合、不删行：
   - `--rename 旧=新`（可重复）或 `--rename-json {"旧":"新"}` 统一列名；
   - `--long id=id,group=group,measure=measure,value=value` 长表转宽，`--long-keep COL`（可重复）保留按 key 恒定的列；`(key, measure)` 重复直接报错，需先查清；
   - `--date COL` 生成 `<col>_days`（从该列最早时间起算，带时区转 UTC）；原始列保留；
   - SQLite 用 `--table`/`--sql`；输出 `<out>` 及同名 `.json`、`.prep.md`，记录源/输出哈希与行数。
   ```sh
   python3 -B "$S/prep.py" /input/long.csv prep/wide.csv \
     --rename 样本=id --rename 组别=group --rename 指标=measure --rename 数值=value --rename 日期=date \
     --long id=id,group=group,measure=measure,value=value --long-keep date --date date
   ```
   跨表合并、复合主键、混合单位、配对/重复测量等更复杂适配写任务专用脚本，保存反查表与规则；字典不明时暂停相关转换并标注限制。
4. **按决策表选图并写配置**：复制 `examples/` 配置或修改 `prof/` 草稿；核对 `source`/表名/版本、`groups` 顺序、`label`/`unit`、缺失码、物理界限 `min`/`max`、`dedup`、尺寸/`dpi`、是否要箱线/误差线/显著性。配置里的 `REPLACE_ME` 会被拒绝。
5. **渲染到新目录，再跑独立 `verify_*`**：失败就修口径/配置/数据，不绕过核验。回读 `figure.png` 与 `gray.png`，查遮挡、刻度、图例、单位、误差线/显著性括号、特殊字符与灰度可辨性。
6. **交付并校验**：用 `deliver.py` 把真实产物复制到 `/app/output`、生成 `delivery_manifest.json`（逐文件 sha256/大小），读取实际 `summary.json`/`mapping.json`/`run.json` 自动填充 `result.json` 中可证明的字段（`case_id`、`status`、`summary`、图件路径、`caption`、`figures`/`files`、同名标量如 `n_source`/`n_significant` 等），最后自动调用 `contract.py`。
   ```sh
   # 先跑 verify，并把真实校验输出保存为日志；仅在核验通过后显式传 complete
   python3 -B "$S/verify_panels.py" /input/data.csv render_panels > work/verify_panels.log
   python3 -B "$S/deliver.py" --case /input/case.json --output-dir /app/output \
     --stage render_panels=. --file "$S"/panels.py=code/panels.py \
     --verification work/verify_panels.log --status complete --report contract_report.json
   ```
   `--stage SRC_DIR[=DEST]` 可多次（`DEST=.` 平铺到根目录）；`--file SRC[=DEST]` 交付代码/配置；`--set key=value` 写 JSON 字面量或字符串（用于手工填写契约额外字段）；默认状态 `partial`，只有完成并核验后才传 `--status complete`；已有非空字段保留，空骨架字段才自动填；重跑同一输出目录时对已存在产物加 `--force`。自动填不了的复杂嵌套字段保留占位并按 `contract_report.json` 的 warning/error 手工补齐，绝不编造数值。
7. 回读 `/app/output/result.json`、`contract_report.json`、`caption.txt` 与最终图件；失败时保留真实错误、退出状态和未完成范围，绝不把部分成果标作完整，也不编造平台分数。

## 2. 图型入口与校验产物

| 科研问题 | 入口与配置 | 能力与默认 | 独立校验与关键产物 |
|---|---|---|---|
| 多测量在 2–12 组间分布比较 | `panels.py <csv\|db> cfg.json <out>`；`examples/panels_config.json` | 1–16 面板，A/B/…编号；默认 `summary: median_iqr`：逐点+中位数+Q1–Q3；可选 `mean_sd`（mean±1 样本 SD）、`mean_sem`（mean±1 标准误）、`mean_ci95`（mean±t·SE 的 95%CI）；`show_box: true` 叠加 Tukey 箱线；`scale: linear\|log`；`sig: welch` 可选两两双侧 Welch t 检验+面板内 Holm 校正，`show_sig: true` 绘制显著括号 | `verify_panels.py` 逐点/逐组独立复算位置、分位数、箱线须与须帽、均值/SD/SE/t 临界值/区间、Welch 统计量/Holm/Cohen's d、括号路径与星号字形、图注、字体与哈希；`rows.json`、`mapping.json`、`comparisons.csv`（启用 welch 时）、`figure.pdf/svg/png/gray.png`、`caption.txt` |
| 多变量相关结构/共线性概览 | `heatmap.py <csv\|db> cfg.json <out>`；`examples/heatmap_config.json` | 2–26 变量；成对完整 Pearson r + Fisher z 95%CI + 双侧 p + Holm；Spearman rho/p/Holm；固定 −1..+1 色标；下三角含对角线、格内带符号数值；缺测/常量 `n/a`；`|r−rho|>0.15` 或 `n<10` 黑点标记 | `verify_heatmap.py` 从源数据重算全部统计、CSV、SVG 每格四角/填充/文字/色标/标记；`correlations.csv`、`mapping.json`、`rows.json`、图件与图注 |
| 两个连续变量关系与线性趋势 | `scatter.py <csv\|db> cfg.json <out>`；`examples/scatter_config.json` | x/y 可 `linear\|log`；可选 1–8 组（颜色+形状+直接标签）；`trend:"ols"` 在绘图尺度拟合，给斜率 95%CI、R²、r、p、n 与均值响应 95%CI 带；`none` 仅描述散点 | `verify_scatter.py` 重算 OLS/80 点趋势网格、核对 SVG 点位/线/带、图注、字体、哈希 |
| 单面板 ≤5 组快速比较/旧兼容 | `draw.py <csv\|db> figure.json <out>` → `verify.py` | 仅线性轴；compare 为横向点+中位数+IQR；scatter 为逐点散点；保留 `example.csv`/`figure.json` | 原版 `rows.json`/`mapping.json`/`run.json` 与 10 项旧核验 |

### 最小调用示例（合成 demo，非平台案例）

```sh
S=/skills/weekly-skill
cd /app/work
# 契约/清点（示例用 demo 目录替代 /input）
python3 -B "$S/inventory.py" "$S/examples" --out inv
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
- `heatmap.py`：Pearson r 按成对完整观测，Fisher z 给近似 95%CI，双侧 p 用 t 分布，Holm 按全部可检验变量对为族；Spearman 用平均秩/t 近似；`|r−rho|>0.15` 或 `n<10` 仅提示查看非线性，不是显著或因果。
- `scatter.py`：`trend:"ols"` 只做单 x 对单 y 线性模型；`xscale/yscale="log"` 对 log10 后的值拟合，斜率单位为 y 单位 / log10(x 单位)；斜率 CI 用 t 分位数与残差 SE；均值响应 95%CI 带**不是预测区间**；`trend:"none"` 不做推断。

## 4. 编码、可读性与导出

- 组间比较共用数值轴、逐点展示并给 n；类别同时用 Okabe–Ito 色盲友好颜色 + 不同 marker + 直接标签/图例，不靠颜色单一编码；无序类别不连线、不以面积/角度夸大差异；对数轴明确标 `[log10]` 并说明非正值排除；截断基线必须说明。
- 热图固定 −1..+1 色标、格内数值；缺测/常量 `n/a`；多变量相关不是因果。趋势图注明阴影带是均值响应 CI 而非预测区间。
- 尺寸按目标刊物毫米尺寸（示例单栏 89 mm、双栏 183 mm），`dpi≥300`；字号/线宽/留白/页边在目标栏宽检查，长标题/窄图自动缩短副标题或换行，不压字号硬塞。
- 字体优先配置 `font`；未指定时按所需字符（含中文）解析本机字体（DejaVu Sans、Noto Sans CJK、WenQuanYi Zen Hei 等），找不到覆盖全部字符的字体时停止并报告缺字，不用方框交付。PDF 用 TrueType 嵌入（校验 `/FontFile2` 且无 `/Type3`）；SVG 文字转路径（不可直接文本编辑）；PNG 与灰度 `gray.png` 按 `dpi` 导出。**字体回退/缺字/文本溢出由 `text_collision_check` 与 verify 拦截**。
- `accessibility.json` 记录色觉模拟近似诊断与灰度亮度差，并保留不同 marker/直接标签冗余编码；诊断不是知觉认证。

## 5. 配置字段速查

公共字段：`source`（数据来源与版本，写入图注）、`title`（中性短标题）、`kind`（`panels`/`heatmap`/`scatter`/旧 `compare`/`scatter`）、`missing`、`dedup`（`review`/`equal_first`/`none`）、`width_mm`、`height_mm`、`dpi`（≥300）、`font`（可选）；SQLite 加 `table` 或 `sql`。

- `panels`：`id`（可空）、`group`、`groups`（2–12，顺序即绘图顺序）、`measures`（1–16；每项 `name`/`label`/`unit` 必填，可选 `min`/`max`/`scale: linear\|log`）、`ncols`（1–5；默认按数量自动，单面板为 1）、`show_box`（默认 false）、`summary`（`median_iqr` 默认、`mean_sd`、`mean_sem`、`mean_ci95`）、`sig`（`none` 默认、`welch`）、`show_sig`（默认 false，需 `sig:"welch"`）、`sig_alpha`（默认 0.05）、`height_mm`（默认按行数，65–300）、`width_mm`（≥75）。组数/测量数超限报错，需拆分或改热图。
- `heatmap`：`measures`（2–26 数值列）、`labels`、`layout`（`lower` 默认/`full`）、`method`（`pearson`）、`secondary`（`spearman`）、`annotate`（默认 true）、`min_n`（默认 3，低于或常量显示 `n/a`）。
- `scatter`：`id`（可空）、`group`（可空；分组时 `groups` 1–8）、`x`/`xlabel`/`xunit`/`xscale`、`y`/`ylabel`/`yunit`/`yscale`、可选 `xmin`/`xmax`/`ymin`/`ymax`（物理有效界限，非显示范围）、`trend`（`none`/`ols`）。无分组写 `"group": null, "groups": ["All observations"]`。
- 旧版 `figure.json` 字段见 `example.csv`/`figure.json`；仅线性轴、≤5 组。新任务优先用 `panels`/`heatmap`/`scatter`。

## 6. 验收、交付与复现证据

1. **`verify_*` 必须独立通过**：`verify_panels.py` 独立重算清洗、分位数、均值区间、Welch/Holm/Cohen's d、括号路径与星号字形数量；`verify_heatmap.py` 独立重算 Pearson/Spearman/Fisher CI/p/Holm 与 91 格几何；`verify_scatter.py` 重算 OLS/趋势带。它们回读 SVG 核对每个点、箱线四角/须帽、误差线/误差帽、均值菱形、显著性括号、热图格、趋势线与 CI 带、图注统计量、字体/导出规格/哈希。SVG 文字已转路径，图注核对用 `caption.txt`；篡改任一几何元素即使同步更新 `run.json` 哈希也应失败。
2. **可复核产物**：`rows.json` 保存每行 1 起始数据记录号的 `keep/exclude`、`reasons`、`flags`、各测量原值/`status`/`value`；`mapping.json` 保存组别/色形/坐标范围/绘图区/统计量/`mean_by_group`/`comparisons`/`drawn_significance`/箱线或趋势明细；`figure.json` 保存最终生效配置；`run.json` 保存输入与产物 sha256；所有新脚本还输出 `accessibility.json`、`summary.json` 并复制渲染/校验脚本副本到输出目录，便于脱离原包复核。
3. **交付检查**：回读 `figure.png`、`gray.png` 与最终 `result.json`，逐一检查极值、相同坐标、离群值、图例、须/误差线、显著性、单位、刻度和特殊字符；核对图注可独立读懂（对象/单位/n/排除/重复/方法/区间或检验定义/限制）。用 `deliver.py` 打包到 `/app/output` 并读 `contract_report.json`；`contract.py` 报错则修复重跑；`delivery_manifest.json` 可用于核对交付文件哈希。失败/部分完成保留真实错误与未完成范围，绝不编造。
4. **依赖与运行时**：Python 3.10+、Matplotlib 3.8+、NumPy 1.24+、Pillow 10+；不依赖 SciPy、pandas 或联网。当前验证环境 Python 3.12.11 / Matplotlib 3.11.0 / NumPy 1.26.4 / Pillow 10.4.0；旧版另在 3.12.14/3.10.7 验证。可在本地 `python -m pip install matplotlib==3.10.7 numpy==2.3.5 Pillow==13.0.0`；Harbor 优先离线运行。

## 7. 边界与失败处理

- `panels`：组数 2–12、测量 1–16，超限报错；`height_mm` 65–300，`dpi≥300`；log 面板非正值排除并记 `nonpositive_log`；Tukey 箱线须只到 1.5 IQR 内实际观测，不是模型 CI。
- 均值区间（SD/SEM/95%CI）基于独立样本与近似正态/独立假设；n=1 无区间；偏态/聚类/配对/重复测量不适用，需改用配对差或其他方法。Welch 检验需独立观测与近似正态；它不等同于配对 t、Mann–Whitney 或重复测量模型；Holm 校正只在当前面板可估计比较族内进行，跨面板不做联合校正；`show_sig` 每面板仅画前 6 个显著括号，完整结果以 `comparisons.csv` 为准；不显著对仍保留在表和 mapping 中。描述性任务不设 `sig`。
- `heatmap`：变量 2–26；成对完整观测；n<`min_n` 或常量显示 `n/a`；相关不等于因果；全常量/无有效变量对会报错或 `unsupported`。
- `scatter`：分组 1–8；OLS 仅单预测变量绘图尺度线性模型；n<3、x 或 y 无变异时趋势标 `not estimable`；log 轴非正排除；均值响应 CI 不是预测区间，不能外推观测范围外。
- `profile_data.py` 推荐基于列类型/唯一值/关键词和 task 关键词；单位自动填充仅来自列名括号/后缀或 task 显式提示（如 `_cm`、`(mg/L)`），否则保持 `REPLACE_ME_UNIT` 并拒绝渲染；长表/日期只给提示与 `prep.py` 命令，不自动改变统计口径；语义不明必须人工改配置或写适配。
- `prep.py` 只做无损列名统一、长转宽、日期数值化，不填补/聚合/删行；重复 `(key,measure)` 报错；输出记录源/输出哈希。
- `contract.py`/`deliver.py` 只校验和填可证明字段，不发明科学数值；`--scaffold` 产物明确未完成；复杂嵌套字段需按报告手工补；空占位仅 warning，类型/缺失/路径错误为 error；`deliver.py` 默认 `partial`，完成并核验后显式 `--status complete`。
- 通用：不填补缺失、不删极值、不伪造数据；多表/多版本、复合键、日期时区、配对/重复测量、生存/时间序列、混合单位等超出模板时写专用适配并保留反查表与证据。遇到未知异常保留真实错误，交付已验证部分与未完成清单。

## 8. 使用增益与本地对照（不是平台分数）

- `scripts/bench_v4.py`：**26/26** 可复跑检查（0 模型调用、合成数据）覆盖 `inventory` 清点、`prep` 长表/中文列/日期、`profile_data` 单位推断/长表日期提示/占位守卫、`panels` mean±SD、mean±SEM、mean±95%CI + Welch/Holm 显著性/Drawn brackets、n=1 边界、log+显著性格局、逐行独立复算、三类篡改检测（误差线、显著性括号、comparisons.csv）、`contract.py` 9 项校验（有效/骨架/缺字段/类型/枚举/case_id/缺路径/NaN/list 形状/输入引用）、`deliver.py` 自动填充/失败退出/保留手工字段。结果见 `assets/bench_v4_report.json`。
- `scripts/real_check_v4.py`：对公开 UCI Iris(150)、Wine(178) 归一化快照跑 `inventory`→`profile`→`panels`（mean±95%CI + Welch/Holm）→`verify`→`deliver`→`contract`：Iris 4 面板/149 保留/12 对比较（12 显著，12 括号）、Wine 13 面板/39 对（35 显著，35 括号）全部独立核验通过，交付合约通过；见 `assets/real_check_v4_report.json`。
- `scripts/bench_v3.py` 在当前 v4 代码上保持 **39/39**；`scripts/bench.py` 保持 **34/34**；`scripts/real_check.py` 的 5 条 UCI 管线（面板 CSV/SQLite 一致性、Wine 13 面板、Wine 热图、Concrete 对数 x+OLS）全部通过，见 `assets/bench_v3_report.json`、`assets/bench_report.json`、`assets/real_check_report.json`。基线为机械模拟的一次性无 Skill 画图，所有合成样本/公开快照不冒充平台案例；平台增益由统一对照决定，不声称任何平台得分。

复跑：

```sh
python3 -B scripts/bench.py --out _bench
python3 -B scripts/bench_v3.py --out _bench_v3
python3 -B scripts/bench_v4.py --out _bench_v4
python3 -B scripts/real_check.py --raw-dir <UCI raw dir> --out _real_check
python3 -B scripts/real_check_v4.py --raw-dir <UCI raw dir> --out _real_check_v4
```

## 9. 示例（合成数据，仅演示接口）

`examples/demo_wide.csv` 有 24 行、3 组（`Control`/`Low`/`High`）、4 个形态测量，无注入缺陷，用于演示 `panels`（含 Tukey 箱线叠加）、`heatmap` 与 `profile_data`；`examples/demo_xy.csv` 有 30 行连续 x/y，用于 `scatter+ols`。旧版 `example.csv` 的合成字典中 `specimen` 为独立记录、`batch` 为无序处理组、`time` 为小时、`depth` 为非负毫米；比较各组观测分布，不估计时间效应。第 19 行重复第 18 行，第 20 行漏录，第 21 行越物理界限；预期 21 行纳入 18 点、每组 6 点；Control 排序 3.1、3.7、4.0、4.3、4.4、4.5，线性插值 Q1=3.775、中位数=4.15、Q3=4.375 mm；SVG 位置误差必须 <0.002 pt。合成数据仅演示接口，不是平台结果。