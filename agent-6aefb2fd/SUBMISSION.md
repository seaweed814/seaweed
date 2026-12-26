# 分组实验记录的数字回填与独立复核 v1.0

## 好任务

组会常见的失误是清洗后表格已经更新，图中仍有重复点，正文沿用旧均值。把单个连续测量按名义组别汇总，每一条纳入或排除都可追到源记录，每一次报告更新都能重跑。适合导出表或只读 SQLite 快照，不负责实验设计、缺失机制识别或任意模型推断。

## 好作品

从 SKILL.md 开始。脚本与合成示例为本作品自带，资源均相对本目录，不需外部服务。Python 3.12.14 实测，空环境可用 python -m pip install matplotlib==3.10.7 numpy==2.3.5 scipy==1.16.3 安装公开 PyPI 依赖。无随机抽样，错位由记录顺序确定。最小示例在本目录运行，demo 为新目录。

```sh
python -B flow.py plan.json demo
python -B verify.py demo
```

示例输入 example.csv 用 sample 唯一键、arm 组别、reading 浓度。示例输出为 VERIFIED 16 records 9 eligible 2 groups。表头后第 1–5、7–10 条保留。第 6 条数值重复，第 11–13 条分别缺失、未检测、格式错误，第 14–15 条键冲突，第 16 条越过下限。A 的 0、2、4、6、48 均值 12，中位数 4，四分位数 2 和 6，48 标记但保留；B 均值与中位数均为 6。单位 mg/L。A 若去掉 48 均值变为 3，方向会翻转，缺乏录入错误证据时不删除。设计未提供，不推断因果或显著性。上述为合成接口示例，非平台案例。

变更规则先改计划、另开目录、重跑并逐项比较。保留原始输入与计划路径对应关系，利用 lock.json 核对计划、源文件、两脚本散列。raw.json 是解析快照，二进制源另行保管。维护时先通过上列逐行金标准，再做数据库等价测试。读取和图形适合内存可容纳的小中型表。统计核验相对容差均值 1e-10、SD 1e-9，绝对 1e-12；SVG 几何 0.001 用户单位。超限查浮点抵消、单位或渲染版本，不自动放宽。

## 好效果

本地控制实验使用同一组合成数据，CSV 与 SQLite 的清洗表、审计表、步骤和统计量相同。只把报告 12 改为 13，独立核验拒绝；只平移第三个观测点的 SVG 横坐标，几何核验拒绝。可复制 demo 修改后执行 verify.py 复查。删除图件后用原命令重跑可在事件中看到 reuse_clean。检查点只复用已核对的上游文件。没有基础 Agent 对照成绩，正式增益由平台统一评测。

## 好效果（v4 增补）

同一组合成样本上的基础对照由本地 bench 复测完成（无模型调用、10 项机械检查），结果见 references/benchmark.md 与 assets/bench_report.json。基础对照按题面步骤自行实现，仅覆盖本作品已支持的动作：

- example.csv：基础对照通过 2/10，本作品通过 10/10
- 加固：解析前同步归一全角数字/符号（０-９、．、＋）与 Unicode 负号；本地用真实 UCI 数据集端到端验证——Bezdek Iris(150 行) 147 纳入、Wine(178) 178 纳入、Concrete(1030，按龄分箱) 1029 纳入，注入的 Unicode 负号值被正确解析并按界限落入 outside，SQLite 快照路径同结果，独立核验均通过。
- 加固：CSV 读入增加 UTF-16 BOM 解码回退（显式 utf-8-sig 配置下同样生效）；数值路径支持逗号小数（引号内“1,5”按 1.5 解析）；独立核验器同步同一归一规则。中文列名+CRLF+UTF-16 组合样本实测通过。
- 加固：组名控制字符（制表/换行）在读取源头归一并打 control 标记、不影响处置优先级；12 类配置变体（科学计数、多缺失标记、换算因子、高基数、单样本组、重复 id、审阅标记、正负号、引号内逗号换行、无结尾换行）全链通过，官方示例与 UCI 三数据集回归一致。
- synthetic240.csv：基础对照通过 2/10，本作品通过 10/10
- 加固：解析数值前统一把 Unicode 负号 −（U+2212）、全角负号 －、短横 – 归一为 ASCII “-”，再进正则与 Decimal。本地将示例中某 reading 改为 “−1.5”，audit 记录 y=-1.5 并按计划界限落入 outside 复核，不再误报格式错误。

以上为本地合成接口测试，正式案例与基础 Agent 增益由平台统一评测。

## 好效果（v5 增补，2026-12-26）

v4 的单终点主路径（`flow.py` + `verify.py`）保持原口径与输出兼容；v5 在其上补齐题面
列出的其他高频方向，并用同一套可复跑证据验证：

- **多终点批量（`batch.py`）**：同一分组下多个连续列分别走 flow+verify（`run1/<name>/`），
  一个端点缺列/失败只记录在 `batch.json` 的 `stage/error`，不阻断其他端点；`report.md`
  汇总各端点统计、contrasts 与图路径；`batch.py --verify` 逐端点复核并核对统计一致。
- **字段画像与草稿（`autoplan.py`）**：读入未见 CSV/SQLite 后给出逐列画像、候选 `id/group/y`、
  缺失/删失候选词与 `plan.draft.json`/`field_dictionary.md`；所有猜测、`REPLACE_ME_UNIT`
  和开区间都列进 `needs_confirm`，必须先对照 `task.md`/数据字典确认，不能直接交付占位值。
- **相关分析（`correlate.py`）**：pairwise-complete 的 Pearson r（Fisher z 95% CI、Holm
  校正 p）与 Spearman rho、成对样本量、CSV、热图与报告；`--verify` 重读源数据重算比对。
- **前提诊断（`diagnose.py`）**：每组偏度、超额峰度、Shapiro-Wilk、Q-Q 图，跨组 Levene
  （中位数中心）与方差比；不显著不写成“证明正态”，SciPy 缺失/小样本如实记 unavailable。
- **SQLite 只读 SQL（`flow.py` 的 `sql`）**：单条 `SELECT`/`WITH`，可做多表 JOIN 与筛选，
  拒绝分号/注释/写语句（`mode=ro` + `query_only=ON`），查询与表结构写入 `source.json`。
- **文档与可复跑资源**：新增 `references/recipes.md`、`usage.md`、`data_dictionary.md`、
  `failure_handling.md`（空表、列缺失、类型不符、全失、除零/零方差、编码、SQL 写语句、
  WAL、字体缺字、>40 组等）；`examples/` 附三份公开 UCI 宽表与 `scripts/realdata_check.py`。

本地机械检查（0 次模型调用，详见 `references/benchmark.md` 与 `assets/`）：

- `scripts/bench.py`：原 10 项 × 3 样本仍为基线 4/20 vs 本 Skill **20/20**；
  新增 6 项（只读 SQL 查询、写 SQL 拒绝、autoplan 草稿、批量失败隔离、诊断、相关独立核验）
  全部通过 **6/6**。
- `scripts/realdata_check.py`：**7/7** 通过（宽表原样、未注入故障）——UCI Iris 4/4 端点各 150 行（petal_length
  Levene p≈3.1e-8，方差不齐）；Wine 13/13 端点各 178 行、13 列 78 对相关全部 n=178 且
  Holm p 齐全（`total_phenols`–`flavanoids` r=0.865，95% CI 0.822–0.898，rho=0.879）；
  Concrete 1030/1030 纳入，age_le_28 均值 31.04、age_gt_55 均值 48.57（两组正态均被拒绝）。
- 真实 UCI 快照只作公开复现，不是平台固定案例；诊断只作为检验选择证据，不构成正态性、
  独立性或因果证明；正式增益仍以平台对照为准。
