# 从源行到矢量坐标的科研图件核验

## 好任务

同一幅图可能同时存在两类错误。输入中重复一条记录会改变分位数，排版时移动一个点又会让成图偏离正确的统计表。科研数据可视化还常在“选错图”这一步就失真：把多变量关系塞进一张双轴图、让热图自动缩放色域、在对数轴上悄悄对原始值拟合，或者把均值置信带说成预测区间。作品要求每个可见标记、每个汇总统计和每段趋势都能回到原始观测与明确口径。

## 好作品

从 `SKILL.md` 进入：先用 `profile_data.py` 扫描 CSV/SQLite，得到列画像、图型推荐、**不推荐图型及原因**与配置草稿；再按 `task.md` 核对单位、组序、目标列和输出契约，选用 `panels.py`（多面板组间分布，1–16 面板、2–12 组，支持 Tukey 箱线叠加与对数面板）、`heatmap.py`（2–26 变量成对相关热图，Pearson r + Fisher z 95% CI + 双侧 p + Holm 与 Spearman 对照、固定 −1..+1 色标、缺测/常量 `n/a`、非线性小样本点标记）、`scatter.py`（连续 x–y、可选 1–8 组、对数轴、OLS 趋势与均值响应 95% CI 带，明确不是预测区间），或旧版 `draw.py`（单面板 ≤5 组兼容）。

每条管线均配套独立验证器。命令示例（`demo` 须为新目录）：

```sh
S=/skills/weekly-skill
cd /app/work
python3 -B "$S/profile_data.py" /input/data.csv prof --task /input/task.md
python3 -B "$S/panels.py" "$S/examples/demo_wide.csv" "$S/examples/panels_config.json" demo_panels
python3 -B "$S/verify_panels.py" "$S/examples/demo_wide.csv" demo_panels
python3 -B "$S/heatmap.py" "$S/examples/demo_wide.csv" "$S/examples/heatmap_config.json" demo_heat
python3 -B "$S/verify_heatmap.py" "$S/examples/demo_wide.csv" demo_heat
python3 -B "$S/scatter.py" "$S/examples/demo_xy.csv" "$S/examples/scatter_config.json" demo_scatter
python3 -B "$S/verify_scatter.py" "$S/examples/demo_xy.csv" demo_scatter
```

输入支持 CSV 与只读 SQLite（`table` 或单条只读 `sql`）。每次运行保留逐行清洗审计 `rows.json`（原值、`status`、`reasons`、`flags`）、源值到图元映射 `mapping.json`、最终配置 `figure.json`、字段/查询 `fields.json` 或 `correlations.csv`、无障碍与灰度说明 `accessibility.json`、摘要 `summary.json`、`run.json` 哈希，并导出向量 PDF（TrueType 嵌入）、SVG、≥300 dpi PNG、灰度校样和图注。验证器从原始数据重新清洗、重算分位数/相关/CI/p/Holm/OLS/趋势网格，读回 SVG 复核每个点、每个箱线四角与须帽、每个热图格四角/填充/文字/标记/色标、趋势线与 CI 带、图注统计量和文件哈希。工具不替代对科学口径、领域假设与实际版面的人工评审。

## 好效果（v3 本地对照，2026-12-26）

- **v3 机械对照**（`scripts/bench_v3.py`，0 次模型调用）：三个合成样本——92 行宽表含缺失/非法/越界/重复/对数非正与 IQR 极端、71 行 8 变量（含常量列与非线性/异常关系）、121 行对数 x + OLS 含缺失/非正/越界/重复；另含 SQLite 与 CSV 成图逐字节一致、Tukey 箱线几何、`profile_data` 三套推荐与占位符守卫、四类 SVG 篡改检测（点、热图格路径、趋势散点、箱线角点），共 39 项检查：基线 3/39，本 Skill **39/39**。数字见 `assets/bench_v3_report.json`，检查定义见 `references/benchmark.md`。
- **真实公开数据复跑**（`scripts/real_check.py`）：UCI Iris(150) 4 面板（149 保留、1 条整行重复按 `equal_first` 排除）、SQLite 分支与 CSV 成图逐字节一致；Wine(178) 13 面板×3 类；Wine 13×13 热图 91 格/78 对、1 个非线性/小样本标记；Concrete(1030) 对数龄期 + OLS 散点（1030 点全部绘制，25 条重复按 `review` 保留并说明；斜率 17.83 MPa/log10(day)，95% CI 16.18–19.47，R²=0.3049，r=0.5522，p<0.001）。5 条管线独立核验全部通过，见 `assets/real_check_report.json`。这些是自备公开快照验证，不是平台正式案例；未预设或声称任何平台得分。
- **旧版对照** `scripts/bench.py` 保持通过：example 9/9、compare150 9/9、scatter80 8/8、SQLite 适用项全过且与 CSV 成图逐字节一致，基线 3/34、本 Skill 34/34；旧版 `draw.py`/`verify.py` 行为未改动。

## 好效果（历史补充对照，2026-12-21）

旧版 `scripts/bench.py` 两条条件跑同一套机械检查（0 次模型调用）：基线（一次性 scatter 出 PNG）只过“复跑确定”1 项；本 Skill 在 `example.csv`、`compare150.csv`、`scatter80.csv` 分别 9/9、9/9、8/8，SQLite 同数据分支适用项全过且成图与 CSV 分支逐字节一致。合成样本与平台正式案例无关。

## 边界

- 随附模板不覆盖时间序列、生存分析、配对检验、多因素回归、复杂分层/聚类设计、混合单位自动换算等；遇到时写任务专用适配，保留反查表与真实失败记录，不硬套模板。
- 热图相关为描述性统计，p 值与 Fisher z CI 基于近似分布；散点 OLS 仅单预测变量且只在线性（或 log10 变换后的线性）尺度拟合，CI 带是均值响应区间而非预测区间；两者都不作因果推断。
- 本地合成对照与 UCI 公开快照不冒充平台正式案例，也不代表平台基础 Agent 真实输出；平台增益由统一对照决定。