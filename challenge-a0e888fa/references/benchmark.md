# 对照基准：aggregate-table-qc（0 次模型调用）

## 协议

两条条件跑同一套机械检查，实现、样本与注入缺陷公开在 `scripts/bench.py`。

- **条件 A（基线）**：无 Skill 的典型清洗——任一指标列转 float/int 失败即整行
  丢弃，不做单位换算，不分缺失/删失，只删完全相同行。
- **条件 B（本 Skill）**：`clean.py <csv> rules.json run` → `verify.py run` 全流程；
  另有 `pipeline.py run/check` 多文件工单管线单独检验。

## 样本（全部自备合成，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| `example.csv`（14 记录/28 单元格，随包） | 金标准 13 保留；含单位混用、科学计数、`<LOD`、ND/NM/-999/空、键冲突 |
| `faulty40.csv`（40 行，bench 内生成） | 注入科学计数、Unicode 负号、`<500` 检出限、ND/NM/-999/空、越界、软警告、未知单位、非整数计数、键重复+冲突 |
| `batch.json` 工单管线 | 多文件顺序合并 → aligned/clean/issues/balance/seal 的 run+check |

## 检查项

c1 字典落实（单位倍率换算、目标单位）；c2 缺失/删失五态区分且不填补；
c3 数值规范化（科学计数、Unicode 负号替换、键 trim+fold）；
c4 按真实业务键去重（equal_first 或冲突隔离，不静默合并）；
c5 硬界/警告界（越界标 invalid，软警告保留标记）；
c6 单元格级溯源（audit 覆盖全部记录、changes.csv 记录转换）；
c7 质量报告一致（keep 计数 == clean.csv 行数，profile 齐全）；
c8 独立核验（有理数复算 + replay identical）；c9 复跑逐字节一致；
c10 批处理管线（run+check 通过）。

## 结果（2026-12-21，云主机，Python 3.12.11）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| example.csv（金标准 13 保留） | 1/9 | **9/9** | 0.53 s |
| faulty40.csv（40 行注入缺陷） | 1/9 | **9/9** | 0.56 s |
| batch.json 批处理管线 | — | **2/2**（BATCH VERIFIED） | 1.76 s |

适用项合计：基线 2/20 → 本 Skill **20/20**。基线只有"复跑确定"通过；五态
缺失分类、单位换算、键级去重、边界处置、单元格溯源、质量一致性、独立复算
均为本 Skill 独有。

## 边界

- 合成样本与平台 3 个正式案例无关；不声称任何正式分数，正式增益由平台统一对照。
- 基线是"无 Skill 常见做法"的机械模拟，不代表平台基础 Agent 的真实输出。
- `<500` 检出限一类单元格会在 audit 中产生额外注释条目，因此 c6 用"记录
  覆盖面 ≥ 源行数"而非精确等于 2×行数。
- 不推断总体参数、不填补无效源值的口径以 SKILL.md 为准。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
