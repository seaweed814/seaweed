# 对照基准：source-linked-figures（0 次模型调用）

本文件记录可复跑检查：v5 输入适配/严格契约/单命令核验套件 `scripts/bench_v5.py`；v4 契约/准备/统计/交付套件 `scripts/bench_v4.py` 与真实数据复跑 `scripts/real_check_v4.py`；旧版单面板对照 `scripts/bench.py`、v3 多面板/热图/散点对照 `scripts/bench_v3.py` 与公开 UCI 快照复跑 `scripts/real_check.py` 保留为回归证据。所有样本均为自备合成样本或公开 UCI 快照，**不是平台正式案例**；数据、注入缺陷、基线实现与检查代码全部在包内公开，任何环境可复跑，不需要模型、网络或平台账号。

## 〇、v5 输入适配与严格交付套件（2026-12-27）

`scripts/bench_v5.py` 共 8 组检查（`assets/bench_v5_report.json`）：raw 无表头 Iris(150×5) 全流程 + 篡改 PNG 拦截；`wine.sqlite`（placeholder `c0..c13`）与 `wine.csv` 同目录时按 `case.json` 选 SQLite 表、跳过 `notes`、恢复标准列名、13 面板/unitless；官方形态未加引号 Concrete 长表头(1030×10)括号配平、`Sample ID` 作 id、`Age` log10 + OLS 趋势独立核验；合成 12 行缺失/真实零表（9 保留、2 实测零有效、2 缺失 + 1 无效分别记账）；`case.json` 列/分组提示、BOM+分号、行尾空列与 CLI `--columns`；strict 契约（拒绝空字符串/空数据数组、放行 `missing_information:[]`、拒绝 scaffold、不伪造未知字段）与 `deliver.py` 自动填充/`--set`；空输出目录守卫与无 task 的 Iris 家族单位识别；官方形态 Concrete 的“按龄期均值+SD 误差线+n”任务 → 推荐 `bars` → 14 柱 n=2…425、零基线独立复算、篡改均值被 `verify_bars.py` 拒绝、strict 契约交付通过。复跑：`python3 -B scripts/bench_v5.py --out _bench_v5`。

## 一、v4 能力与契约套件（2026-12-26）

### 协议

- **性质**：能力回归套件（26 项），只验证当前 Skill 的 v4 能力是否真实可复跑，不构造弱基线；与“无 Skill”对照的差异见第二、三节。
- **数据**：`scripts/bench_v4.py` 在临时目录生成三组合成数据——36 行宽表（3 组×12，2 测量）、n=1 边界表（1+5 行）、20 行长表（中文列“样本/组别/指标/数值/日期”，2 组×5 样本×2 测量，日期 5 天）、SQLite 镜像表；非平台案例。
- **流程**：`inventory.py` → `prep.py`/`profile_data.py` → `panels.py` + `verify_panels.py`（mean±SD、mean±SEM、mean±95%CI、Welch+Holm、n=1、log）→ 三类篡改（误差线、显著性括号、`comparisons.csv`）→ `contract.py` 9 项 → `deliver.py` 4 项。

### 26 项检查

| 类别 | 检查数 | 内容 |
|---|---|---|
| `inventory.py` | 1 | 5 个输入文件的表/库/列/行数/哈希/`case_id`/`output_contract` 完整记录 |
| `prep.py` | 1 | 中文列改名、20 行长表→10 行宽表、`--long-keep date`、`--date` 生成 `date_days`（0–4）、源哈希 |
| `profile_data.py` | 3 | 长表+日期提示；列名后缀 `_cm` 单位自动填 `cm`；未知单位保持 `REPLACE_ME_UNIT` 且渲染被拒 |
| `panels.py` 均值/SEM/CI | 3 | mean±SD、mean±SEM、mean±95%CI 独立重算组均值、样本 SD、SE、t 临界值、上下界并与 mapping/SVG 对上；图注定义与“不是什么”通过 `verify_panels.py`；95%CI 一并在 2 面板×3 对=6 行 `comparisons.csv` 上验证 Welch/Holm：独立重算首对均值差/t/df，Holm 单调且 `significant == holm_p<alpha`，每面板全部显著对括号路径+`<use>` 字形数=星号数 |
| 边界 | 2 | n=1 组无误差线/无检验（`insufficient_n`）且图注说明；log 面板+Welch 括号通过独立核验 |
| 篡改检测 | 3 | 修改误差线路径坐标、修改显著括号路径坐标并同步更新 `run.json` 哈希，仍被 `verify_panels.py` 拒绝；修改 `comparisons.csv` p 值被拒 |
| `contract.py` | 9 | 有效嵌套契约通过并写 report；`--scaffold` 生成全部 required 键但 strict 校验必须拒绝空占位（v5 起空占位为 error）；缺字段、类型错、case_id 不符、引用文件不存在、NaN、list-of-names 契约形状、输入引用（相对路径在 case.json 旁存在）分别正确处理 |
| `deliver.py` | 4 | 真实渲染目录打包+`--set comparison_p=0.0123` 后自动填 `case_id/status/summary/figure/figure_svg/n_source/caption/figures/files` 等并过 contract；错误类型非零退出；缺路径非零退出；已有手工 `summary/comparison_p` 不被覆盖且 `--status` 生效 |

### 结果（云主机，Python 3.12.11 / Matplotlib 3.11.0 / NumPy 1.26.4 / Pillow 10.4.0）

| 套件 | 结果 |
|---|---|
| `scripts/bench_v4.py` | **26/26**（`assets/bench_v4_report.json`） |
| `scripts/real_check_v4.py` | **全链路通过**（`assets/real_check_v4_report.json`） |

复跑：`python3 -B scripts/bench_v4.py --out _bench_v4`。

### v4 真实公开数据复跑（`scripts/real_check_v4.py`）

对公开 UCI Iris(150)、Wine(178) 归一化快照执行 `inventory` → `profile` → `panels`（`summary: mean_ci95`, `sig: welch`, `show_sig: true`）→ `verify_panels` → `deliver` → `contract`：

| 管线 | 结果 |
|---|---|
| `inventory` + `profile`（Iris） | 3 张表；`iris.csv` 150 行；4 个测量单位全部由列名后缀推断为 `cm` |
| Iris mean±95%CI + Welch/Holm | 4 面板，149 行保留（1 条整行重复 `equal_first` 排除）；12 对比较全部显著，12 个括号；首对 `Iris-setosa`–`Iris-versicolor`：mean diff −0.930 cm，t=−10.521，df=86.538，p=3.75e−17，Holm p=7.49e−17，Cohen's d=−2.104；`verify_panels` 通过 |
| Wine mean±95%CI + Welch/Holm | 13 面板，178 行全部保留；39 对比较，35 对显著，35 个括号；`verify_panels` 通过（mapping 保留全部 39 对，不因只画 35 括号而截断） |
| `deliver` + `contract`（Iris） | 输出 17 个文件；自动填 `n_source=150`、`n_significant=12`、状态 `complete`；contract 0 错误通过 |

上述为自备公开快照验证，不是平台正式案例；未使用任何平台白板或声称平台得分。复跑需要从 UCI 下载 `bezdekIris.data`、`wine.data`、`concrete.csv`，原始文件哈希记录在 `assets/real_check_v4_report.json`。

## 二、v3 对照（2026-12-26）

### 协议

- **基线**：无 Skill 的一次性画图——跳过无法转 float 的行，只用 Matplotlib 画一张 100 dpi PNG；不清洗记账、不产映射、不写图注、不做独立核验（`bench_v3.py` 内三份 `baseline_*` 函数）。
- **本 Skill**：`profile_data.py` 可选选型；`panels.py`/`heatmap.py`/`scatter.py` 按配置清洗与渲染；再运行同名 `verify_*` 独立核验。每个样本重复渲染两次比对产物字节一致性（不比较含时间戳的 `run.json`）。

### 样本（`scripts/bench_v3.py` 内生成，与平台正式案例无关）

| 样本 | 内容与注入缺陷 |
|---|---|
| `wide_iris.csv`（92 行，3 组，4 测量） | 3 组×30 基线行 + 整行重复 1 行（`equal_first` 排除）+ 未映射组 1 行；注入 `m1` 缺失 `NA`、`m2` 缺失空串与 `?`、`m3` 非法 `#ERR`、`m3` IQR 极端值 30（保留并标记）、`m4=0` 对数非正、`m2=-2` 低于物理下限 |
| `wine_corr.csv`（71 行，8 变量） | 7 个连续变量（其中 `v4` 含一个极端值造成 \|r−rho\|>0.15）+ 常量列 `const`；注入 4 个缺失、1 个非法 `#ERR`、1 条整行重复（`review` 保留并标记） |
| `concrete_xy.csv`（121 行，x/y） | 对数 x + 线性 y（真实幂律关系加噪）；注入 x 缺失、x=-5（对数非正）、x=1000（超物理上限）、y 缺失、y 极端值、1 条整行重复（`review` 保留） |

### 检查项（共 39 项）

- `wide_iris.csv`（10 项）：`p1` 工单/单位进图注；`p2` 行级清洗记账（缺失/非法/低于下限/对数非正/未映射组/重复/IQR 旗标）；`p3` 每行去向与面板成员追踪；`p4` SVG 逐点几何核验；`p5` 独立线性分位数复核；`p6` 面板字母、标签、单位与每组 n；`p7` PDF/SVG/PNG/灰度与字体（≥300 dpi、`/FontFile2`、无 `/Type3`）；`p8` 灰度模式 L 与 accessibility 报告；`p9` 图注说明 IQR 非 CI、记录数、排除数、重复处理；`p10` 两次运行 SVG/PNG/mapping/rows/caption 逐字节一致。
- `wine_corr.csv`（10 项）：`h1` 变量顺序与 28 对；`h2` 清洗记账与 `n_excluded`；`h3` 逐对成对完整 n；`h4` 独立重算 Pearson r、Fisher z 95% CI、双侧 p、Holm 校正、Spearman rho；`h5` 固定 −1..+1 色阶与色标；`h6` 36 个下三角单元（含对角线）fill/文字/gid/n/a/常量列；`h7` 非线性/异常对触发 `|r−rho|>0.15` 黑点标记；`h8` 图注方法、n 范围、重复处理、描述性声明；`h9` 导出、字体、灰度与 accessibility；`h10` 复跑一致。
- `concrete_xy.csv`（9 项）：`s1` 轴标/单位/log10 声明；`s2` 清洗与对数非正/超限/缺失/重复标记；`s3` 117/121 绘制数与核验；`s4` 独立重算绘图尺度 OLS 斜率、截距、slope CI、R² 与图注统计量；`s5` SVG 趋势线/CI 带几何；`s6` 图注说明 95% 均值响应 CI 非预测区间、斜率单位 per log10、重复保留、p<0.001；`s7` 导出与字体；`s8` accessibility；`s9` 复跑一致。
- 额外 10 项：`db_branch_panels`（SQLite 与 CSV 成图逐字节一致且验证通过）；`show_box_verified`（`show_box: true` 箱线四角/须/帽/中位线与图注通过核验）；`profile_wide_top`/`profile_corr_top`/`profile_xy_top`（三套推荐首名分别为 panels/heatmap/scatter，且不推荐饼图）；`profile_placeholder_guard`（草稿 `REPLACE_ME_UNIT` 被渲染脚本拒绝）；`tamper_panels_caught`、`tamper_heatmap_caught`、`tamper_scatter_caught`、`tamper_box_caught`（改动一个 SVG 点/热图格顶点/箱线角点并同步更新 `run.json` 哈希后，几何核验仍失败）。

### 结果（云主机，Python 3.12.11 / Matplotlib 3.11.0 / NumPy 1.26.4 / Pillow 10.4.0）

| 样本 | 基线 | 本 Skill |
|---|---|---|
| wide_iris.csv（92 行，4 面板，注入缺失/非法/越界/重复/对数非正/极端值） | 1/10（仅复跑确定） | **10/10** |
| wine_corr.csv（71 行，8 变量含常量与非线性） | 1/10 | **10/10** |
| concrete_xy.csv（121 行，log10 x + OLS） | 1/9 | **9/9** |
| 额外 10 项（SQLite、box、profile、tamper） | 0/10 | **10/10** |
| **合计** | **3/39** | **39/39** |

原始值：`assets/bench_v3_report.json`。基线只有三个样本各自的“复跑一致”通过（基线 PNG 本身可复现）；工单信息、逐行清洗、独立重算、发表级导出、图注同源、无障碍与篡改检测均为本 Skill 独有。复跑：

```sh
python3 -B scripts/bench_v3.py --out _bench_v3
```

## 三、旧版单面板对照（2026-12-21，保留）

- **协议**：`scripts/bench.py` 对同一套 10 项机械检查跑两条条件；基线为“跳过非数值行、一次性 scatter 出 100 dpi PNG”，本 Skill 为 `draw.py` + `verify.py`。
- **样本**：`example.csv`（21 行，3 组，18 保留）；`compare150.csv`（150 行，注入缺失/同值重复/键冲突/格式错/离群/越界）；`scatter80.csv`（80 行，注入缺失 x/y 与越界 x）；`s4.db`（`example.csv` 镜像只读 SQLite）。
- **结果**：

| 样本 | 基线 | 本 Skill |
|---|---|---|
| example.csv（compare） | 1/9 | **9/9** |
| compare150.csv（compare） | 1/9 | **9/9** |
| scatter80.csv（scatter） | 1/8 | **8/8** |
| s4.db（SQLite 同数据分支） | —（基线仅读 CSV） | **8/8 适用项全过**（c10 表明与 CSV 分支逐字节一致） |
| **合计** | **3/34** | **34/34** |

原始值：`assets/bench_report.json`。复跑：`python3 -B scripts/bench.py --out _bench`。

## 四、公开 UCI 快照复跑（2026-12-26）

`scripts/real_check.py --raw-dir <目录含 bezdekIris.data, wine.data, concrete.csv> --out <新目录>` 将原始文件规范化为带表头 CSV（并镜像 Iris SQLite），运行五条管线及独立核验；**不包含任何平台案例或预写答案**。

| 管线 | 输入 | 结果 |
|---|---|---|
| Iris panels CSV | 150 行×5 列，3 个物种 | 4 面板；149 行保留、1 条整行重复按 `equal_first` 排除；核验通过 |
| Iris panels SQLite | 同数据入 `iris` 表 | 4 面板；149 行；SVG 与 CSV 分支逐字节一致；核验通过 |
| Wine panels | 178 行×14 列，3 个类别 | 13 面板×3 组；178 行全部保留；核验通过 |
| Wine heatmap | 178 行×13 变量（`equal_first`，无重复） | 91 个下三角单元、78 对；1 个标记对（`color_intensity`–`magnesium`：r=0.19995，Spearman rho=0.35703，\|r−rho\|>0.15；Holm p=0.18629）；核验通过 |
| Concrete scatter | 1030 行，x=龄期（log10），y=强度（线性），OLS | 1030 点；25 条整行重复按 `review` 保留并记录；斜率 17.827 MPa/log10(day)，95% CI 16.180–19.475，R²=0.30491，r=0.55218，p=2.90e-83；核验通过 |

关键交叉核对（与独立实现一致）：Wine `total_phenols`–`flavanoids` r=0.8645635001、p=1.75583895259e-54、Holm p=1.36955438302e-52；`color_intensity`–`hue` r=-0.5218131932、p=8.07500842998e-14、Holm p=5.41025564809e-12。原始哈希与全部字段见 `assets/real_check_report.json`；原始文件 SHA-256：`bezdekIris.data` `0fed2a99…7f97dc`、`wine.data` `6be6b120…6aea659`、`concrete.csv` `6f8164f0…e8e29c6`。复跑需要用户自行从 UCI 下载同名原始文件；包内不携带原始数据或平台案例。

## 边界

- 所有合成样本与公开 UCI 快照均不冒充平台 3 个正式案例；不声称任何平台得分，正式增益由平台统一对照。
- 基线是对“无 Skill 一次性画图”的机械模拟，不代表平台基础 Agent 的真实输出。
- 分位数用 `statistics.quantiles(method="inclusive")` 独立重算；均值/SD/SE/95%CI、Welch 统计量与 Holm 校正、热图 p/Holm、OLS 与趋势网格均独立重算。核验不证明科学口径正确，仍需人工确认刻度、图注与模型假设。
- 复跑两次产物中 `run.json` 含时间戳，确定性比对只覆盖图件与数据产物。