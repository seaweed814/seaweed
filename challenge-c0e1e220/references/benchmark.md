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

## 检查项

c1 按 plan 执行（单位、组序、设计）；c2 审计全覆盖（actions 计数 == 行数）；
c3 假设检验前置（Shapiro-Wilk 每组 + Brown-Forsythe；配对分支换差值 Shapiro）；
c4 分组统计独立复算（n/mean/sd/median/q1/q3，n−1 标准差）；
c5 对比量独立复算（Welch t 的 diff/se/df/t/p/CI，逐项 ≤1e-6）；
c6 CI 与估计量同对象绑定；c7 图件有效（SVG 标记数 ≥ 纳入样本数）；
c8 selftest 全过；c9 复跑逐字节一致；c10 SQLite 分支与 CSV 分支数字一致。

## 结果（2026-12-21，云主机，Python 3.12.11）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| example.csv（金标准 8 纳入，CI [−0.234, 4.234]） | 1/9 | **9/9** | 1.09 s |
| synthetic60.csv（60 行注入缺陷） | 1/9 | **9/9** | 1.09 s |
| paired14.csv（7 对，1 对不完整） | 0/8（基线只做独立样本） | **8/8** | 1.11 s |
| s4.db（SQLite 镜像，与 CSV 一致） | 0/9（基线只读 CSV） | **9/9** | 1.24 s |

适用项合计：基线 2/35 → 本 Skill **35/35**。基线仅"复跑确定"（及自复算的
均值统计）通过；审计全覆盖、假设检验、配对设计、CI 绑定、图件与 SQLite
分支均为本 Skill 独有。

## 边界

- 合成样本与平台正式案例（Iris/Wine/Concrete）无关；不声称任何正式分数。
- 基线是"无 Skill 常见做法"的机械模拟，不代表平台基础 Agent 的真实输出。
- 配对分支（paired14）的 c5 按 n/a 计——其估计量是配对 t，与独立样本基线
  不可直接对照；c3 按其差值 Shapiro 口径检查。
- 不把 p 值当效应量、CI 含零即不作"显著"结论的口径以 SKILL.md 为准。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
