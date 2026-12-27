# 本地对照基准：academic-template-transfer v5（0 次模型调用）

本基准只验证本地真实文件、真实继承关系与真实导出，不代表平台正式案例分数。所有样本均为自造合成模板、论文片段与起始稿，不能冒充平台材料。

## 运行方式

```sh
python3 -B scripts/bench.py --out /tmp/old_bench       # 旧版 10 项机械检查
python3 -B scripts/bench_v3.py --out /tmp/v3_bench      # 旧版回归 + v3 新场景 + 负向探针
python3 -B scripts/bench_v4.py --out /tmp/v4_bench      # v4 交付/自由图片/字体审计/表格编辑/扫描
python3 -B scripts/bench_v5.py --out /tmp/v5_bench      # v5 官方 7 字段合同/工单/规范文件名/页脚负向
python3 -B scripts/bench_v6.py --out /tmp/v6_bench      # v6 语义键合同/证据闸门/审计/mainline/溯源产物
# 可选历史对照（v2 包目录只用于本地能力缺口探针，不是复现必需）
python3 -B scripts/bench_v3.py --out /tmp/v3_bench_ab --v2 <v2-skill-dir>
```

渲染为 LibreOffice 7.3.7.2 真实导出 PDF/PNG；解析用 PyMuPDF 2.1；PPTX 用 python-pptx 1.0.2。环境：Linux 云主机、Python 3.12.11。`assets/bench_report.json`、`assets/bench_report_v4.json`、`assets/bench_report_v5.json` 与 `assets/bench_report_v6.json` 保存 2026-12-27 最新一次完整运行的原始输出（含耗时与逐步返回码）。

## v5 新增能力场景（31 项检查，15.3 s）

| 场景 | 检查点 | 结果 |
|---|---|---|
| T1 起始稿原位编辑 + 5 条工单 + 官方 7 字段合同 | case_scan 识别工单/同模板设计（优先 edit）、workorder 5 条终态（W01/W02/W03 done、W04 压字号 refused_by_policy、W05 越界 not_applicable）、before/after 完整、标题/副标题/整册页脚真实落盘、未命中对象与备注保留、`presentation.pptx`/`presentation.pdf`/`preview/slide-01…02.png`、`result.json.status=ok`、七字段全部非空且与文件哈希一致、`content_map` 2 页带 locators/evidence_count/notes_chars、`compliance_checks` 含继承/导出/工单 pass 且无 hard fail、`exceptions` 记录 W04/W05、合同 strict 通过 | **15/15** |
| T2 无工单 create 模式官方合同 | build/preview/deliver/contract strict、七字段、规范文件、`content_map` 两来源（data+figure）、无虚构 workorder 例外 | **8/8** |
| T3 工单自然语序与拒绝边界 | “统一封面页副标题为…”、“第 2 页标题改成：…”执行；9pt 压字号/拉伸 Figure/删局限性拒绝；备注修改 needs_human；`effective_plan` 字段与 claim 同步、summary 计数正确 | **5/5** |
| T4 缺 FOOTER 占位符负向 | 整册页脚工单不强行加自由框，状态 needs_human，不改写 effective plan | **3/3** |

合计：**31/31**。另有回归：旧版 `bench.py` 适用项 28/28、基线 4/19 不变；v3 新场景 30/30（S6 模板改为真实不同设计以验证 migrate 推荐；同设计起始稿按 v5 规则推荐 edit）；v4 场景 46/46；v3 负向 10/10。`assets/bench_report_v5.json` 保存本次原始输出（含每步返回码）。

## 旧版回归（10 项机械检查）

条件 A 为基线模拟：python-pptx 向模板加页、只填标题，不绑定证据、不做继承审计/渲染复核。条件 B 为本 Skill 全流程。

| 样本 | 基线 | 本 Skill |
|---|---|---|
| create 单页（claim=证据、三要素备注、复核表、PDF） | 2/10 | **10/10** |
| create 双页（measured 锁 8 ms、result、exact=2） | 2/9 | **9/9** |
| edit 模式（跨稿继承、routes、before 文本/备注） | 0/9 | **9/9** |
| 6 项负向探针（引文缺失/不支持锁值/未锁数字/字号过小/备注照抄/claim 不可见） | — | **6/6 拦截** |

适用项合计：基线 4/19，本 Skill **28/28**。基线只偶然保留标题与占位符位置。

## v3 新能力场景（30 项检查）

| 场景 | 检查点 | 结果 |
|---|---|---|
| S1 新建：多段落 + 自由文本框 + 合同 | build/verify、自由框审计（binding=free、fallback_reason）、真实渲染、review、export+contract | **5/5** |
| S2 新建：PDF 原图裁取 + 图注 + 视觉核对 | build/verify、图片占位符绑定、PDF 图区域视觉匹配、review、export+contract | **5/5** |
| S3 起始稿迁移到目标模板（文本+图片+讲稿+路由） | migrate 草稿无 unresolved、build/verify、routes 覆盖所有原对象、渲染、review、export+contract | **6/6** |
| S4 原位多段落改稿 | build/verify、未命中对象 XML 原样保留、渲染、review、export+contract | **5/5** |
| S5 论文 PDF → 模板草稿（含图注候选与裁图） | scaffold 生成≥3 页且图已附着、build/verify、渲染、review、export+contract | **6/6** |
| S6 未知 case.json 扫描 | template/start/docs 识别、audience/seconds/limit/min_pt 识别、缺失路径报告与 migrate 推荐 | **3/3** |

合计：**30/30**。完整 v3 运行（含旧版回归 3 次 LibreOffice 导出、5 个新场景导出与负向探针）最新耗时约 63.2 s；`assets/bench_report.json` 保存本次原始输出。

## v3 负向探针（10 项，全部应拦截）

`free_box_without_reason`、`duplicate_target_slot`、`unlocked_number`、`notes_copied_from_slide`、`picture_not_in_picture_placeholder`、`picture_crop_outside_page`、`start_route_missing`、`start_hash_mismatch`、`contract_missing_field`、`tamper_after_build`：**10/10 按预期失败**（退出码非 0 且错误定位符合预期）。

## v4 新增能力场景（46 项检查）

| 场景 | 检查点 | 结果 |
|---|---|---|
| D1 最终交付 + 顶层字段列表合同 + 字体审计 + 独立复核复制 | build、preview、review、deliver（含 `--review`）、`contract --strict`、`status=complete`、字段填充、`contact_sheet.png`/`previews/`/`template.pptx`/`deliver_manifest.json`、`font_report.json` 与 `render.json.font_audit`、复核文件落地 | **10/10** |
| D2 类型化嵌套合同 | 字符串/数组/对象/枚举/整数/数值、嵌套 `checks` 必填、字段别名（`output_pptx`/`delivery_pdf`/`slide_preview`）、文件清单与 manifest | **7/7** |
| D3 缺 proof 时不伪造完成 | 第一次不带 `--allow-incomplete` 非零退出；带该选项返回 0 且 `status=partial`、无假的 `talk.pdf`、`limitations` 非空、合同仍通过 | **7/7** |
| D4 未解析必填合同字段 | deliver 非零、不编造 `custom_metric`、`unresolved_required` 报告该字段、status=partial | **6/6** |
| F1 模板无图片占位符时使用 `picbox:NAME` | build/verify 与继承审计 `binding=free`/`inheritance_loss=true`/`fallback_reason` 留存、真实渲染、PDF 图片区域视觉匹配、字体审计 | **6/6** |
| F2 自由图片槽负向探针 | 缺 `fallback_reason`、`box_pt` 缺失、与正文自由框重叠均被拒绝 | **3/3** |
| T1 原位编辑原生表格单元格 | `id:N`+`cell:[2,2]` 更新且 `inheritance.json` 记 `native_object`、未命中单元格与标题保留、真实渲染通过 | **5/5** |
| C1 输入扫描增强 | `exact_slides`/`seconds` 写入 options、仅起始稿时自动 `mode=edit` 且 base=起始稿、无 start 重复 | **2/2** |

合计：**46/46**。完整 v4 基准（5 次 LibreOffice 渲染/导出与多次交付）耗时约 41.9 s。

## v6 新增能力场景（37 项检查，34.1 s）

| 场景 | 检查点 | 结果 |
|---|---|---|
| S1 语义键合同（17 个语义键） | build/preview/deliver/contract strict；`presentation/rendered_pdf/slide_previews/speaker_notes/evidence_mapping/slide_plan/template/audit/logs/result_metadata/provenance/change_records/mainline/slide_diff/gold` 全部映射到真实产物（文件路径存在或对象可复算）、`status=complete`、无 `unresolved_required`、闸门 citation_exists/number_provenance=pass、quote_grounded∈{pass,not_applicable}、audit 八项检查结构完整、`source/paper.pdf` 副本落盘、run.log 含 final_status | **24/24** |
| S2 官方 7 字段合同回归 + 新产物 | 七字段仍全部通过且 `status=ok`；`evidence_map.json/audit.json/slide_diff.json/mainline.json/provenance.json/slide_plan.json/run.log` 全部进入 `deliver_manifest.files`；version 升 v6；规范文件 `presentation.pptx`/`presentation.pdf` 存在 | **7/7** |
| S3 工单编辑可追溯 | 闸门诚实（citation_exists/quote_grounded/number_provenance=pass，schematic=not_applicable）；`workorder_report.json` 5 条 done 项 before/after 齐备；`provenance.json` 含源文 sha256；未跑 review 时 `audit.json` 如实记 `review_record_present` 失败而不虚报主产物 | **6/6** |

合计：**37/37**。`assets/bench_report_v6.json` 保存本次原始输出（含每步返回码与闸门明细）。

## 边界

- 所有样本为合成材料，与平台固定案例无关；不声称任何隐藏测试或平台分数。
- 机械检查通过只证明结构、证据绑定、版式继承、PDF 文本/区域、字体审计记录和合同字段一致；科学解释正确性、审美与受众适配仍需人工查看 PNG/PDF。
- 基线是“只填标题”的机械模拟，不代表平台基础 Agent 的真实输出；公平平台对照由平台生成。
- 字体替换、稀疏线稿和 PDF 分块可能使视觉阈值报警或漏报，需看原尺寸 PNG；`font_report.json` 的非致命替换/未嵌入提示应结合 `preview` 图片和 `limitations` 判断，不等于自动验收或自动失败。
- 自由图片槽 `picbox` 只解决模板缺少 PICTURE 占位符时的原生图片放置，并明确记录继承损失；不替代母版设计，不保证与原模板装饰元素不发生视觉遮挡（需看预览与重叠审计）。
- 原生表格编辑只支持 `mode:"edit"` 下的单元格改字，不自动迁移起始稿表格/图表对象，也不新建表格；`migrate.py` 仍可能对表格/组合对象给出 unresolved。