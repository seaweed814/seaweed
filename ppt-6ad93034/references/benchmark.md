# 对照基准：academic-slide-revisions（0 次模型调用）

## 协议

两条条件跑同一套机械检查（c1–c12），实现与样本公开在 `scripts/bench.py`。
渲染用 LibreOffice 真实导出 PDF/PNG，不做任何模拟。

- **条件 A（基线）**：无 Skill 的典型做法——python-pptx 整段替换文字，
  无证据核对、无锁、无 diff、无快照、无渲染复核。
- **条件 B（本 Skill）**：`revise.py apply/verify/restore/pixels/scan/map/autofix/struct`
  全流程 + `preview.py` LibreOffice 导出文本核对 + `deck.py` 指纹、证据绑定、
  scaffold / export 交付门禁。

## 样本（自造起始稿与论文摘句，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| S1 单页 | 缩短结论句（保留限定短语 "on the bench"、锁定数字 "8 ms"），restore 回滚、像素级 diff、渲染文本核对；另跑 autofix 与 5 项负向探针 |
| S2 双页 | 第 1 页 result + 第 2 页 method 各一处修订，逐页证据绑定 |
| S3 scaffold | 真实页索引 → 含数字/图表号的候选主张草稿 → 直接 build+verify（2 页） |
| S4 layout-aware scaffold | 真实 inspect 模板后的 title/content 版式选择 |
| S5 multi-doc scaffold | 2 篇来源（main+suppl）逐页绑定 doc |
| S6 中文全角论文 | 全角数字/标点经 NFKC 归一后仍能锁住数字与图表号（2 页） |
| S7 struct（v4.6） | 3 页起始稿 delete 第 2 页 + move 第 3 页到首位：页面载荷/备注/母版逐字节一致；expect 不符即拒绝且不落目录 |

## 检查项

c1 计划校验（round/base_sha256/证据 kind/时间预算）；c2 目标精度（命中的
shape+run 与 before/after 一致）；c3 证据绑定（quote 在源文、kind 合法、
refs 有效）；c4 数字锁（after 含全部锁值、无未锁定数字）；c5 限定短语
保留；c6 最小改动（包成员清单不变）；c7 快照回滚（recovered == base 散列）；
c8 像素范围（可见变化在目标框内、框外 0 变化）；c9 渲染文本（导出页数
匹配、claim 在 PDF 文本层）；c10 负向探针全部拦截；c11 scaffold 主张抽取；
c12 autofix 整稿纠错（损坏出处+超时 → 修复后 apply 通过，不可修即拒绝）。

## 结果（2026-12-23，云主机，Python 3.12.11，python-pptx + PyMuPDF + LibreOffice）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| S1 单页单处修订（锁 8 ms，含 autofix/负向） | 2/10 | **11/11** | 10.5 s |
| S2 双页两处修订（result+method） | 2/10 | **9/9** | 10.5 s |
| S3 scaffold（索引→草稿→建稿+核验） | 0/1 | **1/1** | 0.5 s |
| S4 layout-aware scaffold | — | **1/1** | — |
| S5 multi-doc scaffold | — | **1/1** | — |
| S6 中文全角论文（NFKC） | — | **1/1** | — |

适用项合计：基线 4/20 → 本 Skill **24/24**。v4.6 新增 S7 struct 自检 2/2
（s1_struct_verified、s2_bad_expect_rejected），不计入上表分母。

## v4.8 新增：原生图表系列数值编辑（revise.py chart）

| 断言 | 内容 | 结果 |
|---|---|---|
| t1_chart_verified | 2 页起始稿（1 张柱形图，2 个系列）改第 2 个系列 [4,5,6]→[4,5.5,7]，rc=0，产出 talk.pptx 与 charts.json | 通过 |
| t2_readback_and_sibling_series | 重新打开：新值回读一致、同图另一系列不变、页数与其它页标题不变 | 通过 |
| t3_bad_expect_rejected | expect 写成 [4,5,6.5] 时拒绝且不创建输出目录 | 通过 |

合计 **3/3**（报告字段 `v48_checks`，不并入 24 项适用计数）。

## v4.9 新增：图片换源（revise.py picture）

| 断言 | 内容 | 结果 |
|---|---|---|
| p1_picture_verified | 2 页稿第 1 页有 1 张 PNG，按 expect_sha256 换成另一张 PNG，rc=0 且产出 pictures.json | 通过 |
| p2_readback_sha_and_frame | 重新打开：图片 blob 的 sha 等于新文件，边框 [left,top,width,height] 与记录一致，第 2 页标题不变 | 通过 |
| p3_frame_recorded | pictures.json 记录的边框等于 3in×2.25in 的 EMU 值 | 通过 |
| p4_bad_expect_rejected | expect_sha256 写成 0×64 时拒绝且不创建输出目录 | 通过 |

合计 **4/4**（报告字段 `v49_checks`，不并入 24 项适用计数）。

## v4.10 新增：两轮链式改稿 + 仅备注修改（revise.py apply / verify / restore）

- 样本：脚本生成 1 页 pptx（标题 Bench test、正文 "The measured delay was 8 ms on the bench."、备注 "Old note about 8 ms."）。
- 断言 5 项（v410_checks）：n1 r1（改正文）→ r2（以 r1 为父稿仅改备注）两轮 apply 均通过；n2 r2 的 changed_parts 只有 ppt/notesSlides/notesSlide1.xml、pages[0].changed=true、parent=r1 哈希；n3 verify 回放 r2 通过；n4 restore r2 得到与 r1/talk.pptx 逐字节相同的文件；n5 r2 的 slide1.xml 与 r1 逐字节相同、备注读回 "New note about 8 ms."、正文读回 "Delay on the bench was 8 ms."。
- 结果 5/5；原 24/24、v46 2/2、v48 3/3、v49 4/4 不变。

## 边界

- 合成起始稿与平台正式案例无关；不声称任何正式分数；基线是"无 Skill
  整段替换"的机械模拟，不代表平台基础 Agent 的真实输出。
- 渲染文本核对只能证明文字可提取，字体替代与视觉布局仍须人工看图。

## v4.12 新增：入口失败结构化（guard）

样本：五类真实触发条件（页数超预算、目标形状不存在、父稿指纹过期、来源 PDF 缺失、目标目录已存在）。断言 8 项（v412_checks）：

| 断言 | 含义 | 结果 |
|---|---|---|
| g1_page_limit_kind | 页数超限 → kind=page_limit_exceeded | 通过 |
| g2_slot_kind | 目标槽位不存在 → kind=template_slot_missing | 通过 |
| g3_stale_kind | 父稿指纹过期 → kind=stale_base | 通过 |
| g4_missing_source_kind | 来源缺失 → kind=source_missing | 通过 |
| g5_export_kind | 目标目录已存在 → kind=export_failed | 通过 |
| g6_hint_and_marker | failure.json 含中文 hint，且落 FAILED.txt | 通过 |
| g7_no_partial_output | 失败不留半成品输出目录 | 通过 |
| g8_message_on_stderr | 完整错误进 stderr，stdout 只留摘要 | 通过 |

合计 **8/8**；base 24/24、v48 3/3、v49 4/4、v410 5/5 保持全绿。

同输入端到端对照（`ab/run_ab.py`）：产物包内容哈希与第一版一致，5 条边界由抛栈变结构化失败，0 退化。

## v4.14 新增：可复用骨架与真实入口一致性

样本：`assets/request.template.json`、`assets/plan.template.json`，配 make_base 夹具。断言 5 项（v414_checks）：t1 两模板可解析且 pages/slides 为列表；t2 request 模板键集覆盖 case_id/round/base_sha256/docs/audience/limit/seconds/pages/changes，变更项覆盖 page/area/shape/run/before/after/why/refs/locks；t3 plan 模板键集覆盖 case_id/mode/base/docs/audience/limit/seconds/slides，页覆盖 layout/seconds/claim/sources/fields；t4 把模板填成夹具实际值后 revise.py apply 退出 0 且产出 talk.pptx；t5 占位项有明确尖括号标记。结果 **5/5**。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```

## v5 新增：整段改写、原生图表创建、图注候选、append、合同校验

样本与脚本公开在 `scripts/bench_v5.py`（合成夹具，0 次模型调用；渲染/合同使用本机依赖）。8 项断言全部通过（`assets/bench_report.json` 的 `v5_checks`）：

| 断言 | 内容 | 结果 |
|---|---|---|
| a1_para_rewrite_apply_verify_restore | 正文一段含 3 个 run：用 `para` 整段改写后 apply/verify 通过，首 run 格式保留、其余 run 清空、notes 不变；restore 与原稿 SHA 一致 | 通过 |
| a2_negative_before_and_mixed_rejected | 错误 before、同 shape 混用 run+para 均拒绝且不落目录 | 通过 |
| b1_native_chart_build_verify_export | CSV 三类别两系列创建原生柱图；build/verify 通过，回读 categories/series/values 一致，evidence 记录 chart，export 成功 | 通过 |
| b2_chart_negative_rejected | 缺数据文件、图注字段缺失均拒绝且不落目录 | 通过 |
| c1_figmap_raster_above | 合成 PDF（图上注下）：检出 Figure 1，rect 覆盖图片，method=raster_image_above、confidence=high，生成预览，pages=1 | 通过 |
| d1_scaffold_title_and_body | 模板 inspect 后 scaffold：封面不重复填副标题；内容页拆 ph:0 短 claim + ph:1 完整句；build 通过 | 通过 |
| e1_append_preserves_template | 模板已有 1 页样例：append 新页后已有页/备注不变，总页数 2，evidence base_pages=1、新页 slide=2 | 通过 |
| f1_contract_checks | 合法 result.json 通过；缺字段、类型错、交付文件不存在、NaN 四种均非 0 | 通过 |

同时 v4 系列回归仍全绿（2026-12-26 复跑）：`skill_pass 24/24`、基线 4/20、负向 5/5、v46 2/2、v48 3/3、v49 4/4、v410 5/5、v412 8/8、v414 5/5。

## 复跑

```sh
python3 -B scripts/bench.py --out /tmp/ppt6_bench
python3 -B scripts/bench_v5.py --out /tmp/ppt6_bench_v5
```
产物：`bench_report.json`、`bench_v5_report.json`。包内 `assets/bench_report.json` 为上述结果摘录。
