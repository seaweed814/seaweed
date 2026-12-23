# 对照基准：paper-evidence-talk（0 次模型调用）

## 协议

两条条件跑同一套机械检查（c1–c11），实现与样本公开在 `scripts/bench.py`。
渲染用 LibreOffice 真实导出 PDF/PNG，不做任何模拟。

- **条件 A（基线）**：无 Skill 的典型做法——python-pptx 只把 claim 填进标题、
  notes 填 explain，无证据绑定、无锁、无模板校验、无渲染核对。
- **条件 B（本 Skill）**：`deck.py preflight/build/verify/scaffold/export/index/mergeindex/inspect`
  + `preview.py` LibreOffice 导出 + `review.py` 源先复核表。

## 样本（自造论文摘句与模板，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| S1 论文→单页 | 主张+正文，锁 8 ms / Table A，result 只挂 primary evidence |
| S2 论文→双页 | measured 结果页 + method 页，逐页证据 |
| S3 数字/单位页 | 20 °C → 40 °C 逐字加锁并核对单位 |
| S4 scaffold | 真实页索引 → 草稿 → build+verify（2 页） |
| S5 layout-aware scaffold | 真实 inspect 模板后的版式选择 |
| S6 multi-doc scaffold | 2 篇来源（main+suppl） |
| S7 中文全角论文 | 全角数字/标点 NFKC 归一后照常锁住 |
| S8 edit 模式原生表格 | 单元格内改字（锁 8 ms、before 守卫） |
| S9 定性论文（v4.6） | 全文无数字无图表号：scaffold 回退按句长抽句（`_scaffold.qualitative_fallback=true`），仍可 build |

## 检查项

c1 预检（页数/时间/字段/证据/锁/单位）；c2 证据绑定（quote/locator 在原页）；
c3 锁与数字（格式数字必须在锁内且锁在引文里）；c4 母版完整（masters/layouts/theme
哈希不变）；c5 占位符绑定（layout 与 slot 一致）；c6 备注生成；c7 审计回放
（evidence.json 逐键等于重算）；c8 渲染文本（PDF 页数/文本层/字型）；
c9 review 复核表全过；c10 六项负向探针全部拦截；c11 scaffold 主张抽取。

## 结果（2026-12-23，云主机，Python 3.12.11，python-pptx + PyMuPDF + LibreOffice）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| S1 论文→单页（锁 8 ms / Table A，含 6 项负向探针） | 2/10 | **10/10** | 5.7 s |
| S2 论文→双页（measured+method） | 2/9 | **9/9**（c10 探针只在 S1 跑） | 5.6 s |
| S3 数字/单位页（20–40 °C） | 0/9 | **9/9** | 5.5 s |
| S4–S8 scaffold/中文/表格 | 0/1 每项 | **1/1 每项** | — |

适用项合计：基线 4/20 → 本 Skill **33/33**。v4.6 新增 S9 定性论文兜底自检
1/1（q1_fallback_used），不计入上表分母。

## 边界

- 合成论文摘句与平台正式案例无关；不声称任何正式分数；基线是"无 Skill
  填标题"的机械模拟，不代表平台基础 Agent 的真实输出。
- 渲染文本核对只能证明文字可提取，字体替代与视觉布局仍须人工看图。

## v4.8 新增：图表题注定位（deck.py figmap）

合成 2 页 PDF（第 1 页 1 条题注 + 1 条行内提及，第 2 页 1 条表题注），3 项断言：

| 断言 | 内容 | 结果 |
|---|---|---|
| f1_captions_located | items 恰为 [("Fig. 1", 1), ("Table 2", 2)] | 通过 |
| f2_mentions_filtered | "Figure 1 shows…" 被归入 skipped_mentions 且不重复计入 items | 通过 |
| f3_bbox_and_counts | 每条有 4 元 bbox 且 x1>x0，counts 为 figures=1 / tables=1 | 通过 |

合计 **3/3**（报告字段 `v48_checks`，不并入 33 项适用计数）。

## v4.9 新增：交付导出与时长汇总（deck.py export）

在 S2 的 build 产物上跑 `deck.py export plan.json v1 delivery`，4 项断言：

| 断言 | 内容 | 结果 |
|---|---|---|
| e1_export_ok | rc=0，产出 delivery/slides.json 与 delivery/notes.md | 通过 |
| e2_timing_total_matches | timing.total_seconds 等于各页 seconds 之和，budget_seconds=60，within_budget=true | 通过 |
| e3_cumulative_end | per_slide 的 end_seconds 逐页累计，最后一项等于 total_seconds | 通过 |
| e4_evidence_exported | slides.json 每页 sources 条数与 plan 一致 | 通过 |

合计 **4/4**（报告字段 `v49_checks`，不并入 33 项适用计数）。

## v4.10 新增：整页删除/调序（deck.py struct）

- 样本：脚本生成的 3 页 pptx（Title 1/2/3 + 各自备注）；ops = move from 3 to 1 → delete page 3，expect [3,1]。
- 断言 5 项（v410_checks）：s1 结果页序为 Title 3, Title 1 且备注同步为 Note 3, Note 1；s2 ops.json 写出 old_to_new={"3":1,"1":2}、order、before_pages；s3 expect 与 ops 不符时拒绝、不落目录（"expect does not match ops"）；s4 越界页拒绝、目标目录已存在拒绝；s5 母版/版式/主题 XML 逐字节不变。
- 结果 5/5；原 33/33 与 v48 3/3、v49 4/4 不变。

## v4.12 新增：入口失败结构化（guard）

样本：五类真实触发条件（页数超上限、占位符不足、字体缺失、来源缺失、目标目录已存在）。断言 8 项（v412_checks）：

| 断言 | 含义 | 结果 |
|---|---|---|
| g1_page_limit_kind | 页数超限 → kind=page_limit_exceeded | 通过 |
| g2_placeholder_kind | 模板占位符不足 → kind=template_slot_missing | 通过 |
| g3_font_kind | 字体缺失 → kind=font_missing | 通过 |
| g4_missing_source_kind | 来源缺失 → kind=source_missing | 通过 |
| g5_export_kind | 目标目录已存在 → kind=export_failed | 通过 |
| g6_hint_and_marker | failure.json 含中文 hint，且落 FAILED.txt | 通过 |
| g7_no_partial_output | 失败不留半成品输出目录 | 通过 |
| g8_message_on_stderr | 完整错误进 stderr，stdout 只留摘要 | 通过 |

合计 **8/8**；base 33/33、v48 3/3、v49 4/4、v410 5/5 保持全绿。

同输入端到端对照（`ab/run_ab.py`）：产物包内容哈希与第一版一致，4 条边界由抛栈变结构化失败，0 退化。另修复 restructure() 的模块级 `P=Path` 缺失（被 import 时 NameError）。

## v4.14 新增：页级大纲与金标准骨架

样本：`assets/plan.template.json`、`assets/gold.template.json`，配 fixtures/s1_slide/make_sheet 夹具。断言 6 项（v414_checks）：t1 两模板可解析；t2 plan 键集覆盖入口必需字段且页含 explain/boundary/transition；t3 gold 键集覆盖 pages/docs/template/required/seconds，页含 roles/layout/claim/seconds/cue/evidence，证据含 doc/page/locator/quote/keep；t4 填实后 deck.py build 退出 0 并产出 talk.pptx；t5 填实后 review.py 退出 0 并产出 review.json；t6 占位项有标记。结果 **6/6**。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
