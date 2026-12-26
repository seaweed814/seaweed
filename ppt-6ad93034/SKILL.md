---
name: academic-slide-revisions
description: "Generate or revise editable academic PowerPoint presentations from supplied papers, real templates and starting decks. Use for evidence-backed generation, per-slide revision, whole-paragraph or run edits, audience/language rewrites, figures, native charts, page reordering, rollback and export checks. 学术PPT生成、按页修改、图表引用、版本回退与交付核验。"
---

# 学术演示：按证据生成、精确改稿与可复核交付

先读 `/input/case.json`、`task.md`、`environment/resources.yaml`、全部论文/附录、模板和起始稿，不从文件名猜结论。工作区 `/app/work`，交付区 `/app/output`，`K=/skills/weekly-skill`；所有命令在工作目录运行，每轮用新目录，不覆盖原件或已验收版本。

## 0 锁定输入与主路径

先回显：`case_id`、`output_contract` 全字段/类型、受众/语言、总时长、精确页数或上限、模板/起始稿路径、导出格式、必保留对象。`task.md` 与 `case.json` 冲突时以实际文件和更具体约束为准。

| 输入 | 主路径 | 核心命令 |
|---|---|---|
| 起始稿 + 局部改字 | 最小改稿 | `revise.py scan` → 写 `request.json` → `apply` → `verify` |
| 起始稿 + 删页/调序 | 结构编辑 | `revise.py struct ops.json base.pptx out1`，再做文字改稿 |
| 从论文新建 | 生成 | `inspect` → `index` → 写 `plan.json` → `build` → `verify` |
| 模板多母版/复杂版式 | 生成 + 版式选择 | 额外 `inspect template.pptx layouts.json`，`scaffold` 选项加 `layouts` |
| 模板带样例页/起始稿追加页 | 追加生成 | plan 用 `"mode":"append"`，`slides` 只列新增页，`limit/exact` 为总页数 |
| 论文 + 补充材料 | 多文档 | 分别 `index` 后 `mergeindex`，`sources[].doc` 对应 |

主路径跑完即可交付；`map/autofix/scaffold/figmap/chart/picture/export` 只在任务确实需要时用，不为展示功能多跑。

## 1 证据与内容规则

- `python3 -B "$K/deck.py" index paper.pdf pages.json` 建物理页索引（PDF 页从 1 起）；多文档 `mergeindex main=p1.json suppl=p2.json pagesM.json`。扫描/双栏/公式错乱先 OCR 或渲染核对，无法核实标缺失。
- 每个来源写 `doc/page/locator/kind/quote`；`quote` 与 `locator` 必须出现在所引页（全角按 NFKC 归一）。`kind` 取 `measured/method/simulation/theory/schematic/prior/context/limitation/interpretation/metadata`；`result:true` 必须引用 `measured/simulation/theory`。
- 每个可见数字都进该字段 `locks`，且锁值能在被引 `quote` 或 `locator` 找到；完整量加单位、图/表号、方法名、编号都进 `locks`；不能丢失的限定词进 `retain`；改数/删数写 `correction_reason`。备注里的数字必须来自引用原文、locator 或所引页号。
- 每页一条主张：`claim` 必须是某字段的可见文本；标题写结论句或问题，正文给条件/比较。备注写看哪里、为什么重要、边界/追问、过渡，不复读页面。页序按问题→缺口→方法→比较→局限→结论；时限不足先压背景和次级参数，不删限制。
- 相关不写因果，不显著不写等效；核对实验组、基准、分母、单位、误差含义。缺图/缺表/只有位图时用有出处的正文或表格数值，或引用真实原图并标缺；不生成替代曲线、不编造数据。
- 保留真实母版、主题色、字体、页脚和占位符；不要整页截图代替可编辑元素。长标题先改写/意群换行，不无限缩字；记录实际最小字号与字体。

## 2 生成路径（deck.py）

1. 有模板先 `python3 -B "$K/deck.py" inspect template.pptx layouts.json`，查看母版/版式/占位符 `ph:N`、`id:N` 与几何。`create` 要求模板 0 页；已有样例页或向已有稿追加新页用 `append`。无模板时用环境已有空白 PPTX。
2. 需从论文裁真实图：`python3 -B "$K/deck.py" figmap paper.pdf figmap.json previews/` 得 `label/caption/rect`（PDF 点、左上原点）、`method`、`confidence`；必须打开 `previews/` 确认无裁切，低置信度或 `text_region_candidate` 只是候选。
3. 写 `plan.json`（骨架 `assets/plan.template.json`）。顶层：`case_id`、`mode`（`create|edit|append`）、`base`、`docs`、`audience`、`limit`、`seconds`、`min_pt`、`slides`；需精确页数加 `exact`（`append` 按总页数）。每页：`layout:[master,layout]`、`role`（cover/background/method/result/limitation/conclusion 等）、`seconds`、`claim`、`sources`、`fields`、`explain/boundary/transition`，可带 `picture` 或 `chart`。
   - `fields` 的 `slot` 用 `ph:N` 或 `id:N`，每槽一段；标题通常 `ph:0`、正文 `ph:1`；`refs` 指向本页 `sources` 下标；原生表格用 `slot` + `cell:[行,列]`（一基）。`edit` 模式另需每字段 `before` 与每页 `before_notes`。
   - `picture`：`{"slot":"ph:1","ref":0,"rect":[x0,y0,x1,y1],"caption":"与可见图注字段一致且含来源 locator"}`；槽位须为图片占位符。
   - `chart`（仅新建可编辑原生图表）：`{"slot":"ph:1","kind":"column|bar|line|pie|doughnut","data":"chart1.csv","title":"...","source":"Figure 1","caption":"与可见图注字段一致","refs":[0],"x_title":"...","y_title":"..."}`；`data` 须为实质 CSV（首列类别、其余列数值）或 JSON（`categories` + `series`），禁止 inline 造数或目测位图；改已有图表值用 `revise.py chart`，细节见 references/tools.md。
4. 快速草稿：`python3 -B "$K/deck.py" scaffold pages.json options.json plan.json`（用真实页索引抽候选句、自动选版式并拆标题/正文）；之后逐页修正 `kind/result/locks/locator/版式/slots/seconds`，草稿不是完成稿。
5. `python3 -B "$K/deck.py" build plan.json out1` 校验并写 `talk.pptx`、`evidence.json`；再 `python3 -B "$K/deck.py" verify plan.json out1` 重放；失败看 `failure.json`，不原样重试。
6. 每版真实渲染：`python3 -B "$K/preview.py" plan.json out1 render1`（LibreOffice→PDF/逐页 PNG、`render.json` 记字体与文本层）；打开 PNG 查遮挡/溢出/裁切/图例/上下标。无渲染器时第四参数传真实导出 PDF，否则如实记录未渲染。

## 3 改稿路径（revise.py）

1. `python3 -B "$K/revise.py" scan initial.pptx scan.json` 记录每个可编辑 run/段落及指纹；不使用相似重建稿顶替起始稿。
2. 写 `request.json`（骨架 `assets/request.template.json`）：`case_id/round/base_sha256`（取 scan 指纹）、`docs/audience/limit/seconds`、`pages`（**所有页**，含 `page/role/claim/seconds/boundary/sources`）、`changes`。
   - 改单 run：`{"page":1,"area":"slide","shape":3,"run":0,"before":"旧 run","after":"新 run","why":"...","refs":[0],"locks":["8 ms"],"result":true}`；`run` 是该形状内跨段的 `a:p/a:r` 顺序号（与 `scan.json` 的 `runs` 下标一致）。
   - **整段改写（跨多 run）**：查 `scan.json` 的 `paras`；`editable:true` 时用 `"para":段落序号` 代替 `run`，`before/after` 写整段全文；脚本写入首 run（保留格式）、清空同段其余 run，不改变段结构；同一形状不能混用 `run/para`。含域、换行、超链接的受保护段落只能 `run` 编辑。
   - 仅改备注：`area:"notes"`，可用 `run` 或 `para`，同样要 `refs/locks/retain`，不影响页面像素。
   - `retain` 列不能丢的短语（before/after 都要在）；`refs` 指向该页 `sources`；改数写 `correction_reason`；`why` 写理由；`result:true` 只用于实测/模拟/理论定量结论。
3. `python3 -B "$K/revise.py" apply request.json initial.pptx r1` 只改获准 XML，校验其他包成员不变，写 `diff.json/request.json/parent.pptx`；再 `verify request.json r1`。下一轮以 `r1/talk.pptx` 重新 scan；回退用 `restore r1 restored.pptx` 并核对指纹。
4. 改稿渲染：`python3 -B "$K/preview.py" request.json r1 render1`；有旧渲染时用 `revise.py pixels r1 render0 render1 pixel_diff.json` 查未授权页/仅改备注页无可见变化。有变化先查渲染器/字体/日期，再查母版、溢出、隐式重排；框内也逐页看图。
5. 删页/调序先写 `ops.json`（`case_id/round/audience/base_sha256/before_pages/ops/expect`）：`{"op":"delete","page":N}` 或 `{"op":"move","from":a,"to":b}`（当前顺序一基），`expect` 为执行后原页码顺序；运行 `python3 -B "$K/revise.py" struct ops.json base.pptx r1`。`expect` 不符即拒绝；之后改文字需对 `r1/talk.pptx` 重新 scan。
6. 改已有原生图表值用 `revise.py chart`，换单张图用 `revise.py picture`（参数见 `references/tools.md`）；不要用文本框伪造可编辑图表。

## 4 交付与合同

- 生成交付：`deck.py export` 写 `delivery/slides.json`、`delivery/notes.md` 并校验证据/合同；改稿交付保留 `diff.json` 及每页 `claim/sources/changes`。
- 用 `python3 -B "$K/contract.py" /input/case.json result.json --output-dir /app/output --report contract_report.json` 校验 `case_id`、`output_contract` 字段/类型、NaN/Infinity 与结果引用的文件；`--scaffold` 只生成待填骨架。
- `result.json` 保留原 `case_id` 与合同全部字段，填真实状态、页级主张、来源定位、秒数、生成/修改文件、导出格式、未完成项与限制；文件路径相对 `/app/output`（或写 `/app/output/...`），最终 PPTX、讲稿、预览/证据复制到输出目录后复跑 `contract.py` 并逐个重开确认；不得把计划或未执行检查写成完成。
- 失败结构化：写 `failure.json`（`status/command/kind/hint/error`）与 `FAILED.txt`，退出码 3，不留半成品；按 `kind/hint` 改计划或路径，不原样重试。
- 预算 64 次模型请求、900 秒、单响应 16384 tokens：先落盘可打开初稿和 `result.json`，再做增强并留时间渲染/合同检查。

## 5 边界与按需工具

不处理 OCR 引擎开发、论文写作/综述、统计建模或图表美化；不修改母版/版式/主题，不把整页截图当幻灯片，不从位图猜数。模板缺槽位用 `inspect` 选兼容版式或原生文本框并记录原因；组合、公式、图层、SmartArt 等特殊对象用环境原生工具，保留原件、映射与验证记录。`figmap` 只给候选框，裁图前目视确认；`chart` 只接受可核验的 CSV/JSON 数据；备注数字、图注、单位和不确定性仍要逐条人工核对。

按需命令：`revise.py map targets.json pages.json map.json`（找候选来源）、`revise.py autofix scan.json map.json draft.json fixed.json`（修复失效 sources）、`revise.py chart/picture`（改已有图表值/换单图）、`deck.py scaffold pages.json options.json plan.json`（论文索引起草，之后必须逐页修正）、`deck.py figmap paper.pdf figmap.json previews/`（图注候选框，必须目视确认）、`deck.py export plan.json out1 delivery result.json [contract.json]`（证据/讲稿导出）。

详细参数与边界情形见 `references/tools.md`；JSON 骨架见 `assets/request.template.json`、`assets/plan.template.json`；合成最小调用示例见 `examples/README.md`。
