# SUBMISSION.md — ppt-710fbc72 学术 PPT 模板与格式适配

## 好任务

**任务选择**：`ppt-710fbc72` 的「学术 PPT 模板与格式适配」，重点是真实模板套用后的版式继承、页内内容与源论文/图表一致、整册可复跑，以及 PPTX 与导出 PDF/PNG 的一致性。适用对象是需要按指定 `.pptx` 模板把论文/研究材料做成学术汇报的科研人员与 Agent；典型输入是 `case.json`/`task.md`、真实可编辑模板、论文 PDF/TXT、必要时一份待适配的起始稿；期望产出是真实套用模板的可编辑 PPTX、页级证据与继承记录、逐页讲稿、真实渲染核对记录、可复用的 plan/gold 配置与符合 `output_contract` 的 `result.json`。

**不处理**：不替代论文精读与文献综述，不自动生成论文中没有的科学结论或数据，不承担 PPT 软件/母版设计，不把整页截图或图片当作可编辑稿；没有 LibreOffice 时不伪造导出渲染结果。**为什么值得做**：这个任务高频且可机械检查，但常见失败（占位符继承假套用、数字抄错、页脚/字号层级不一致、改一页坏一册、导出后字体替换/文字溢出）都能在本地复现，做成规则与脚本后可显著减少返工。

## 好作品

**入口与分工**：`SKILL.md` 是流程入口与硬规则；`case_scan.py` 扫描未知输入路径与 audience/seconds/limit/min_pt 约束并生成 `options.json` 草稿；`deck.py` 负责 `inspect`（母版/版式/占位符/主题字体色板）、`index`（PDF/TXT 分页）、`figmap`（PDF 图注候选与裁图预览）、`build/verify`（preflight、证据/锁/备注、模板完整性、占位符位置）与 `export`（交付副本、`slides.json`/`notes.md`、按合同骨架写 `result.json`）；`scaffold.py` 从论文页与模板生成带来源的草稿 plan/gold（可读 figmap 附真实 PDF 图片）；`migrate.py` 把起始稿的标题/多段落正文/图片/备注迁到目标版式并写覆盖 routes；`adapt.py` 负责跨稿哈希与 routes 全覆盖、母版/版式/主题链、槽位绑定、自由框与页脚审计；`preview.py` 用 LibreOffice 真导出 PDF/PNG 并核对可见字段、字号/字体/颜色、溢出、图片视觉区域；`review.py` 用独立 gold 做源文优先复核；`contract.py` 校验 `result.json` 对 `output_contract` 字段/类型/NaN/路径的存在性。`assets/` 放 plan/gold 文本模板与基准证据，`examples/` 放最小字段示意，`references/tools.md` 与 `references/benchmark.md` 给出命令、参数、报错处置与复跑协议。

**主要步骤和判断规则**：① 先 `case_scan`/`inspect`/`index`，只从真实文件读候选，绝不猜测模板或源文；② 有起始稿走 `migrate` 草稿并审计对象路由，无起始稿走 `scaffold` 草稿；③ 页级主张必须是图/文可见字段原文，source 的 `quote` 与 `locator` 必须逐字出现在所引物理页，数字必须进 `locks` 且被引文支持，备注三句必须独立于页面文本；④ 模板槽位只按 `ph:<idx>` 绑定，缺槽才用 `slot:"box:NAME"` 并强制 `fallback_reason`，`inheritance.json` 明示 `binding:"free"` 与 `inheritance_loss:true`；图片必须绑 PICTURE 占位符，caption 必须与可见图注一致，PDF 裁框必须落在页内；⑤ 改稿只动 plan 列出的槽并验证未命中对象 XML 不变，起始稿必须匹配 sha256 且 routes 覆盖全部对象；⑥ 构建后必须经 `adapt.py check`、`preview.py` 真实渲染与 `review.py` 独立复核，再由 `export`/`contract.py` 交付；任何失败都带槽位/页号报错，未验证项不得写进结果。新案例复用只需重新替换 `options.json`、plan/gold 与最终交付文件，脚本与规则不变。

## 好效果

2026-12-26 在 Linux 云主机（Python 3.12.11、python-pptx 1.0.2、PyMuPDF 2.1、LibreOffice 7.3.7.2）用自造合成模板、论文片段与起始稿完成本地实测，原始输出在 `assets/bench_report.json`：旧版 10 项机械检查回归，本 Skill **28/28**，只填标题的机械基线 **4/19**；v3 新场景 **30/30**（多段落+自由框+合同 5/5、PDF 裁图+图注+视觉核对 5/5、起始稿文本/图片/讲稿迁移 6/6、原位多段改稿且未改对象保持 5/5、论文 PDF→模板含图草稿 6/6、未知 `case.json` 输入发现 3/3）；另有 **10/10** 负向探针按预期拦截（自由框缺原因、重复槽、未锁定数字、备注照抄、图片放非图片槽、裁框越界、routes 缺项、起始稿哈希不符、合同缺字段、构建后篡改）。另在中文 5 页、英文带图、纯文本迁移、含图迁移等合成样例上端到端跑通构建→渲染→复核→导出。一次完整 v3 基准（含多次真实 LibreOffice 导出）耗时 98.6 秒。上述均为本地合成验证，**不代表平台正式案例分数，也未编造任何平台分数或未做过的检查**。

**失败与限制**：`migrate.py` 对多图、表格、组合对象、多母版、无标题占位符等复杂起始稿只生成草稿或列入 unresolved，需人工补 plan，不宣称全自动；`figmap` 的 PDF 图注框与裁框是候选，必须看预览 PNG 确认，不能声称自动验收；`scaffold.py` 只做结构化草稿，科学表述取舍需人工判断；`preview.py` 的文字/字号/颜色核对不能完全替代人眼审美与科学正确性检查，字体缺失或线稿分块可能造成视觉阈值误报/漏报；`contract.py` 覆盖常见 `output_contract` 形状，若平台合同使用未覆盖的 JSON Schema 关键字，仍需按 `case.json` 人工核对并重跑。
