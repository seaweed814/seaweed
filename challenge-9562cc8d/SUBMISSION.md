# 从源行到矢量坐标：契约—准备—成图—核验—交付

## 好任务

同一幅图可能同时存在两类错误：输入重复一条记录会改变分位数，排版时移动一个点又会让成图偏离正确的统计表。科研数据可视化还常在“选错图”和“口径没写清”这一步就失真：把多变量关系塞进双轴图、让热图自动缩放色域、在对数轴上悄悄对原始值拟合、把均值置信带说成预测区间，或者不说明误差线是 SD、SEM 还是 95% CI。作品要求每个可见标记、每个汇总统计和每段趋势都能回到原始观测与明确口径，并能按工单契约交付。

## 好作品

从 `SKILL.md` 进入，按“契约—清点—整理—选型—渲染—核验—交付”执行：

1. `inventory.py` 只读清点 `/input`（文件哈希、CSV/TSV 列画像、SQLite 表/列/行数、`case.json` 的 `case_id`/`output_contract`、`task.md` 预览、列名单位提示）；`contract.py` 生成未完成骨架并校验字段/类型/枚举/路径，避免漏交或类型错。
2. `profile_data.py` 扫描 CSV/SQLite，给出列画像、图型候选、**不推荐图型及原因**与配置草稿；列名括号/后缀或 task 明确单位时自动填入，否则保持 `REPLACE_ME_UNIT` 并拒绝渲染；长表/日期列给出 `prep.py` 提示。
3. `prep.py` 做无损准备：列名统一、长表转宽、保留按 key 恒定的列、日期转 `<col>_days`；不填补、不聚合、不删行；重复 `(key,measure)` 报错；保存源/输出哈希与 `.prep.md`。
4. 绘图主线：
   - `panels.py`：1–16 面板、2–12 组；默认中位数+Q1–Q3，可选 `mean_sd`、`mean_sem`、`mean_ci95` 三种误差线，图注逐项写明定义与“不是什么”；`show_box: true` 叠加 Tukey 箱线；`scale: log`；`sig: "welch"` 做两两双侧 Welch t 检验 + 面板内 Holm 校正并输出 `comparisons.csv`，`show_sig: true` 画显著括号（完整结果不截断在图上）。
   - `heatmap.py`：2–26 变量成对相关热图，Pearson r + Fisher z 95%CI + 双侧 p + Holm 与 Spearman 对照，固定 −1..+1 色标、缺测/常量 `n/a`、非线性/小样本点标记。
   - `scatter.py`：连续 x–y、可选 1–8 组、对数轴、`trend:"ols"` 在绘图尺度拟合并给斜率 95%CI、R²、r、p、n 与均值响应 95%CI 带（明确不是预测区间）。
   - 旧版 `draw.py` 保留单面板 ≤5 组兼容。
5. 每条管线配套独立 `verify_*.py`：从原始数据重新清洗，重算分位数/均值区间/Welch/Holm/Cohen's d/相关/CI/OLS/趋势网格，读回 SVG 核对每个点、箱线四角与须帽、误差线与帽、均值菱形、显著性括号路径与星号字形、热图格、趋势线与 CI 带、图注、字体/导出规格和哈希；即使同步更新 `run.json` 哈希，改动一个几何元素也应失败。
6. `deliver.py` 把真实产物复制到 `/app/output`、生成逐文件 sha256 的 `delivery_manifest.json`，从实际 `summary.json`/`mapping.json`/`run.json` 自动填充 `result.json` 中可证明的字段（`case_id`、`status`、`summary`、图件、`caption`、`figures`/`files`、同名标量），默认 `partial`，核验通过后显式 `--status complete`，最后自动调用 `contract.py` 并写 `contract_report.json`；复杂字段不能自动填时保留占位并按报告手工补齐。

命令示例（`demo` 须为新目录；`$S` 为 Skill 根目录）：

```sh
S=/skills/weekly-skill
cd /app/work
python3 -B "$S/inventory.py" /input --out inv
python3 -B "$S/contract.py" /input/case.json --scaffold work/result_draft.json
python3 -B "$S/profile_data.py" /input/data.csv prof --task /input/task.md
python3 -B "$S/panels.py" "$S/examples/demo_wide.csv" "$S/examples/panels_config.json" demo_panels
python3 -B "$S/verify_panels.py" "$S/examples/demo_wide.csv" demo_panels
python3 -B "$S/heatmap.py" "$S/examples/demo_wide.csv" "$S/examples/heatmap_config.json" demo_heat
python3 -B "$S/verify_heatmap.py" "$S/examples/demo_wide.csv" demo_heat
python3 -B "$S/scatter.py" "$S/examples/demo_xy.csv" "$S/examples/scatter_config.json" demo_scatter
python3 -B "$S/verify_scatter.py" "$S/examples/demo_xy.csv" demo_scatter
python3 -B "$S/deliver.py" --case /input/case.json --output-dir /app/output \
  --stage demo_panels=. --verification work/verify_panels.log --status complete --report contract_report.json
```

输入支持 CSV 与只读 SQLite（`table` 或单条只读 `sql`）。每次运行保留 `rows.json`、`mapping.json`、`figure.json`、`fields.json` 或 `correlations.csv`（含 `comparisons.csv`）、`accessibility.json`、`summary.json`、`run.json` 哈希，并导出向量 PDF（TrueType 嵌入）、SVG、≥300 dpi PNG、灰度校样和图注。工具不替代科学口径、领域假设与最终版面的人工评审。

## 好效果（v4 本地对照，2026-12-26）

- **v4 机械对照**（`scripts/bench_v4.py`，0 次模型调用，合成数据）：**26/26**。覆盖 `inventory` 文件/表/哈希/contract 清点；`prep` 中文长表 20 行→10 行宽表 + 日期天数；`profile_data` 单位推断、长表/日期提示、占位符守卫；`panels` mean±SD、mean±SEM、mean±95%CI + Welch/Holm（6 对、6 括号、独立重算 t/df/均值差与 Holm 单调性、SVG 星号字形数）、n=1 边界、log+显著性；篡改误差线/显著性括号/`comparisons.csv` 均被拒；`contract.py` 9 项（有效/骨架/缺字段/类型/枚举/case_id/缺路径/NaN/list 形状/输入引用）；`deliver.py` 自动填充、错误类型/缺路径退出、保留已有手工字段。数字见 `assets/bench_v4_report.json`，定义见 `references/benchmark.md`。
- **v4 真实公开数据复跑**（`scripts/real_check_v4.py`）：UCI Iris(150) 均值 95%CI + Welch/Holm：4 面板、149 保留（1 条整行重复按 `equal_first` 排除）、12 对比较全部显著并绘制 12 括号；首对 `Iris-setosa` vs `Iris-versicolor` 均值差异等均独立核验（mean diff −0.930 cm，t=−10.521，df=86.54，p=3.75e−17，Holm p=7.49e−17，Cohen's d=−2.104）。Wine(178)：13 面板、39 对比较、35 对显著、绘制 35 括号；两套均通过独立核验；`inventory`/`profile`/`deliver`/`contract` 全链路通过。见 `assets/real_check_v4_report.json`。这些是自备公开快照验证，不是平台正式案例；未预设或声称任何平台得分。
- **回归保持**：`scripts/bench_v3.py` 在当前 v4 代码上仍 **39/39**（基线 3/39）；`scripts/bench.py` 仍 **34/34**（基线 3/34）；`scripts/real_check.py` 的 5 条 UCI 管线（Iris 面板 CSV/SQLite 成图逐字节一致、Wine 13 面板、Wine 91 格热图、Concrete 1030 点对数 x+OLS）仍全部通过；见 `assets/bench_v3_report.json`、`assets/bench_report.json`、`assets/real_check_report.json`。

## 边界

- 随附模板不覆盖时间序列、生存分析、配对检验、多因素回归、复杂分层/聚类设计、混合单位自动换算等；遇到时写任务专用适配，保留反查表与真实失败记录，不硬套模板。
- 均值区间（SD/SEM/95%CI）依赖独立样本与近似正态；n=1 无区间；Welch 检验不适用于配对/重复测量，`show_sig` 每面板最多画 6 个显著括号，完整结果以 `comparisons.csv` 为准；Holm 校正只在面板内比较族内进行。
- 热图相关为描述性统计，p 与 Fisher z CI 基于近似分布；散点 OLS 仅单预测变量且只在线性（或 log10 变换后的线性）尺度拟合，CI 带是均值响应区间而非预测区间；两者都不作因果推断。
- 本地合成对照与 UCI 公开快照不冒充平台正式案例，也不代表平台基础 Agent 真实输出；平台增益由统一对照决定。