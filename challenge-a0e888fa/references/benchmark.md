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
| `transcript32.csv`（32 行，bench 内生成） | 转录/编码故障：全角数字与全角单位、en dash 负号、千分位逗号、NBSP/细空格千分位、UTF-8 误读为 Latin-1 的 mojibake 单位（`Âµg/mL`）、希腊 mu `μg/mL`，同时保留 S2 的状态覆盖 |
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

## 结果（2026-12-23，云主机，Python 3.12.11）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| example.csv（金标准 13 保留） | 1/9 | **9/9** | 0.57 s |
| faulty40.csv（40 行注入缺陷） | 1/9 | **9/9** | 0.57 s |
| transcript32.csv（32 行转录故障） | 1/9 | **9/9** | 0.54 s |
| batch.json 批处理管线 | — | **2/2**（BATCH VERIFIED） | 1.87 s |

适用项合计：基线 3/29 → 本 Skill **29/29**。transcript32 的 repair_steps 覆盖
`fullwidth_normalize`、`unicode_minus`、`thousands_sep`、`thin_space`、
`unit_mojibake`、`unit_variant:nfkc`、`scale`、`unit_label` 八类步骤。基线只有"复跑确定"通过；五态
缺失分类、单位换算、键级去重、边界处置、单元格溯源、质量一致性、独立复算
均为本 Skill 独有。

## v4.7 新增：七类交付边界样本（对齐评分「可靠体验」异常清单）

用同一个 rules.json 造 8 个最小输入，只断言结构化记录（quality.json 的 status/anomalies、
failure.json 的 kind、退出码），不看模型输出：

| 情形 | 输入 | 断言 | 结果 |
|---|---|---|---|
| 空表 | 只有表头 | rc=0, status=empty, anomalies 含 empty_input | 通过 |
| 全列缺失 | x 列整列空 | anomalies 含 all_missing:x | 通过 |
| 编码乱码 | 单位写成 Âµg/mL | anomalies 含 encoding_repaired:* | 通过 |
| 单位不明 | 单位 furlong | anomalies 含 unknown_unit:x | 通过 |
| 主键冲突 | 同键两条不等值 | anomalies 含 key_conflict:x | 通过 |
| 文件损坏-解码 | 二进制 0x00/0xff 垃圾 | rc=3, kind=corrupt_file, 落 failure.json 与 FAILED.txt | 通过 |
| 文件损坏-截断 | 引用未闭合的 ragged 行 | rc=3, kind=corrupt_file | 通过 |
| 权限不足 | chmod 000 的输入 | rc=3, kind=permission_denied | 通过 |

合计 **8/8**（报告字段 `v47_checks`，不并入上面的 29 项适用计数）。

## v4.8 新增：审计图（missing_rate.svg / bounds.svg）

在 S1 的 run1 目录上跑 `chart.py quality.json all.csv charts`，6 项断言：

| 断言 | 内容 | 结果 |
|---|---|---|
| h1_chart_files | 两个 SVG 与 chart.json 都产出 | 通过 |
| h2_denominators_match | 图中每条的分母与 quality.json 的 missing.count/denominator 一致 | 通过 |
| h3_svg_parses | 两个 SVG 可被 XML 解析 | 通过 |
| h4_no_nan_inf | SVG 文本不含 nan / inf | 通过 |
| h5_bounds_ticks_match_kept | bounds.svg 的刻度数等于 all.csv 中 keep 且有值 的行数 | 通过 |
| h6_deterministic | 连跑两次三个文件逐字节相同 | 通过 |

合计 **6/6**（报告字段 `v48_checks`，不并入 29 项适用计数）。

## v4.9 新增：跨表主键对齐（align.py）

合成左右两表（左 4 行键 a/B/C/D，右 3 行键 A/B/E，两表都有列 n），4 项断言：

| 断言 | 内容 | 结果 |
|---|---|---|
| n1_join_counts | left join 后 4 行，matched=2，unmatched_left=[[c],[d]]，unmatched_right=[[e]] | 通过 |
| n2_key_norm_and_collision | trim+fold 后 " a " 命中 A；重名列变成 n_left/n_right，表头顺序正确；cardinality=one_to_one | 通过 |
| n3_dup_right_rejected | 右表键 B 重复且 dup_right=error → 非零退出、不落目录、报 duplicate right key | 通过 |
| n4_inner_rows | how=inner → 2 行且 matched=2 | 通过 |

合计 **4/4**（报告字段 `v49_checks`，不并入 29 项适用计数）。

## v4.10 新增：可逆性自证（revert.py）

- 样本：S1（example.csv，14 行）与 S4（transcript32.csv，32 行，含全角数字/乱码单位/NBSP 等修复）。
- 断言 4 项（v410_checks）：r1 由 audit.jsonl 的 raw 原文重建 example 源表与 example.csv 逐格一致；r2 transcript32 同样一致（证明乱码/全角修复前的原文被完整保留）；r3 把源表一个单元格改掉（n 12→13）后退出码 1 且报 `first=1:n`、`mismatches=1`；r4 `--out revert.json` 写出 status=identical、rows=14、columns=5、mismatches=0、first_mismatch=null。
- 结果 4/4；原 29/29 与 v47 8/8、v48 6/6、v49 4/4 不变。

## 边界

- 合成样本与平台 3 个正式案例无关；不声称任何正式分数，正式增益由平台统一对照。
- 基线是"无 Skill 常见做法"的机械模拟，不代表平台基础 Agent 的真实输出。
- `<500` 检出限一类单元格会在 audit 中产生额外注释条目，因此 c6 用"记录
  覆盖面 ≥ 源行数"而非精确等于 2×行数。
- 不推断总体参数、不填补无效源值的口径以 SKILL.md 为准。

## v411：自动配置草案（报告字段 `v411_checks`）

`autoconf.py` 从源表（可选数据字典、工单）起草 rules.json，10 项机械检查全部通过：

| 检查 | 判据 | 结果 |
|---|---|---|
| b1_draft_validates | 草案通过 clean.validate，autoconf.json 状态为 draft | 通过 |
| b2_every_column_has_role_and_evidence | 每个表头列都有 role、来源、置信度与证据 | 通过 |
| b3_missing_codes_inferred | ND / NM / -999 被推断为受支持的缺失语义 | 通过 |
| b4_no_invented_factors | 无字典时只保留目标单位，ug/L、ppm 等进入 needs_confirm | 通过 |
| b5_dictionary_factors_applied | 有字典时采用文档给出的换算系数，样本回放无 unknown_unit | 通过 |
| b6_long_layout_detected | 长表按 metric 列取值生成指标规则 | 通过 |
| b7_preview_recorded | 样本回放的状态写进 autoconf.json | 通过 |
| b8_blocked_reports_honestly | 列宽不一致的输入返回退出码 3 并写 failure.json / FAILED.txt | 通过 |
| b9_draft_runs_full_table | 草案可直接被 clean.py 全表执行 | 通过 |
| b10_needs_confirm_structured | 每条待确认项都含 field / issue / evidence / question | 通过 |

合计 **10/10**（不并入 29 项适用计数）。base 29/29、v47 8/8、v48 6/6、v49 4/4、v410 4/4 保持全绿。

## v4.12 增补：入口失败结构化与同输入对照

三个入口（clean.py / pipeline.py / verify.py）失败时统一落盘 failure.json + FAILED.txt 并退出 3。冒烟：`python3 verify.py nonexistent_dir` → rc=3、kind=input_missing、hint 与 cwd 齐全、无半成品目录。

同输入端到端对照（`ab/run_ab.py`，第一版包 vs 本版包，同一份源表与规则）：

| 项目 | 第一版 | 本版 |
|---|---|---|
| clean.csv sha256 | b163cce3… | b163cce3…（一致） |
| audit 单元数 / 保留条数 | 28 / 13 | 28 / 13 |
| 文件损坏 | 抛栈无结构化产物 | rc=3，kind=corrupt_file |
| 权限不足 | 抛栈无结构化产物 | rc=3，kind=permission_denied |

边界 +2、退化 0；候选独有能力 4 项（跨表对齐、审计图、可逆自证、无配置起草）。bench 各项计数不变。

## v4.14 新增：随包数据字典模板

样本：`dictionary.template.csv` + `example.csv`。断言 7 项（v414_checks）：d1 模板随包存在；d2 autoconf 用模板产出的草案 status=draft 且通过 clean.validate；d3 fields.json 覆盖源表每一列；d4 ug/L→mg/L 系数 0.001 被真实采用；d5 min=0 / max=10 / warn_max=8 被真实采用；d6 草案交给 clean.py 跑完全表退出 0；d7 至少一列的 source 标为 dictionary。结果 **7/7**。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```


## v5 新增：修订 2 转录故障链与质量报告（`v5_checks`，13 项）

`scripts/bench.py` 在 `v5/` 子目录构造合成回归（与平台正式案例无关）：

- `revision2.tsv`（UTF-16 BOM 制表符，6 行）：`5.2 mg/L`、`5.2 × 10³ µg/L`、`4 300 µg/L`、`nd`、`-999.0`、`5.2×10³ μg/L`；配 `dictionary.csv`（同指标多行多单位：mg/L、µg/L、μg/L、ug/L、mcg/L）+ `qc_rules.json`（target/min/max/limits/missing/ref）+ `workorder.md`（`key: sample` / `metrics: value`）。`autoconf.py` 依次传两份 `--dict` 和 `--order`，产出草案后 `clean.py` + `verify.py` 全流程。
- `gbk.csv`（GB18030 中文表头/样本）：验证编码嗅探不被 cp1252 误吞。
- `embedded_wide.csv` + `embedded_wide_qc.csv`：无 unit 列的宽表，字典 `target_unit=mg/L`；单元格 `5.2 mg/L`、`5200 µg/L` 必须用显式单位各自倍率换算，而不是被固定目标单位当成 unparsed。
- `mu.csv`：源单位希腊 `μg/mL`，字典只写微符号 `µg/mL`，两行都须 keep。
- 对 `revision2` 的 qc 输出运行 `report.py` 两次并比对五个报告文件逐字节一致；核对 `quality_summary.json` 的 total 等于 `quality.json`、9 项 checks 全 ok、Markdown 记录数/可用格数一致、`cleaned_wide.csv` 与 `row_decisions.csv` 行数等于源记录数、`cleaned_long.csv` 行数等于 keep 格数；验证 `report.py qc qc` 非零退出且不在 qc 内写报告。

| 项 | 判据 | 结果 |
|---|---|---|
| v5a_utf16_autoconf | UTF-16 BOM 编码、long 布局、草案 status=draft | 通过 |
| v5b_gbk_detected | GBK 编码识别、草案 status=draft | 通过 |
| v5c_multi_dict_target_unit | 两份字典合并，target=mg/L，µg/L 与 μg/L 倍率 0.001 都保留 | 通过 |
| v5d_workorder_key_metric | 工单 key=sample、metrics=value 写入规则 | 通过 |
| v5e_embedded_sci_superscript | embedded_unit/sci_notation/superscript_exponent/space_thousands 均出现且 4 行 keep | 通过 |
| v5f_sentinel_equivalent | `-999.0` 以 sentinel_equivalent 命中字典 `-999` → entry_missing | 通过 |
| v5g_full_clean_verify | 草案跑全表 clean rc=0、verify rc=0、replay identical | 通过 |
| v5h_mu_symmetry | 希腊 μ 源单位匹配微符号 µ 字典，两行 keep | 通过 |
| v5i_report_deterministic | 两次 `report.py` 五个产物逐字节一致 | 通过 |
| v5j_report_numbers_match | summary.total==quality.total，9 项 checks ok，Markdown 记录/可用格一致 | 通过 |
| v5k_downstream_tables | cleaned_wide/row_decisions 行数=记录数，cleaned_long 行数=keep 格数 | 通过 |
| v5l_report_refuses_qc_dir | `report.py qc qc` 失败且不写报告进 QC 目录 | 通过 |
| v5m_fixed_embedded_units | 无单位列+fixed_unit+内嵌单位仍按单元格单位换算，verify replay identical | 通过 |

合计 **13/13**；原 29/29（基线 3/29）与 v47 8/8、v48 6/6、v49 4/4、v410 4/4、v411 10/10、v414 7/7 保持全绿。
