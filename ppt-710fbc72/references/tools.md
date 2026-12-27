# 工具与参数参考（academic-template-transfer v5）

所有脚本仅依赖 Python 3.10+、`python-pptx>=1.0`、`lxml`、`Pillow`、`PyMuPDF`（`import pymupdf`）与可选 LibreOffice/`soffice`。脚本无网络调用、无模型调用；`-B` 避免生成 `__pycache__`。路径默认相对 plan 所在目录；JSON 禁止重复键与 NaN/Infinity。

## 1 脚本一览

| 脚本 | 作用 | 只读/写入 |
|---|---|---|
| `case_scan.py` | 扫描未知 `case.json` 的候选模板/起始稿/文档路径与 audience/seconds/limit/exact/min_pt，并列出同目录未点名候选文件、模板已有页数与哈希；检测 `output_contract` 官方 7 字段、`slide-workorder.json` 与同模板设计；写 `options.json` 草稿与 `case_scan.json` | 只读输入，写报告/选项 |
| `workorder.py` | 发现并解析 `slide-workorder.json`（`case.json` 指定/`artifacts/`/当前目录/`input/`/`materials/`），逐条分类/执行/拒绝/判不可用/转人工，写 `workorder_report.json` 与 `plan.effective.json` | 只读输入/plan，写报告/生效 plan |
| `deck.py inspect` | 读取模板/稿件的 `file`、`sha256`、尺寸、主题字体/色板、每母版/版式占位符与页面对象 | 写 JSON |
| `deck.py index` | 将 PDF（或换页符分隔的 UTF-8 txt/md）转成物理页 `pages.json` | 写 JSON |
| `deck.py figmap` | 从 PDF 找 `Figure/Fig./图` 图注候选框，保存候选 JSON 与预览 | 写 JSON/PNG（候选，需目视） |
| `scaffold.py` | 论文页索引 + 模板 inspect → `plan.draft.json` / `gold.draft.json` 草稿 | 写草稿 |
| `migrate.py` | 起始稿 + 目标模板 + 文档页索引 → 迁移草稿 plan/gold 与覆盖路由报告 | 写草稿 |
| `deck.py build` | 按 plan 在真实模板上生成 `talk.pptx`、`evidence.json` 并做 preflight/verify（支持自由文本框、自由图片槽、原生表格单元格改稿） | 写新目录 |
| `adapt.py scan` | 记录起始稿每个对象（形状/图片/备注）与 sha256，供 routes 使用 | 写 JSON |
| `adapt.py apply` | 构建 + 继承审计（版式/母版/主题链、槽位绑定、字体、自由框/自由图框、原生对象、图片、页脚） | 写新目录 + `inheritance.json` |
| `adapt.py check` | 对已存在输出重放构建校验与继承审计（不写盘） | 只读 |
| `preview.py` | 用 LibreOffice 真实导出 PDF/PNG 或检查外部真实 PDF（复制为 `proof/talk.pdf`）；逐槽检查文字、字号、字体/颜色、溢出、页脚、图片区域，并写 `font_report.json` | 写预览目录 |
| `review.py` | 用独立 `gold.json` 对成稿做源文优先复核（claim、证据、图注、备注、模板、PDF） | 写 review 目录 |
| `deck.py export` | 复制中间件到目录，写 `slides.json`/`notes.md`，可选按合同骨架填 `result.json`（最终交付用 `deliver.py`） | 写目录 |
| `deliver.py` | 最终交付：重放 verify/audit、复制 PPTX/PDF/PNG/证据/继承/字体报告/复核、生成官方规范 `presentation.pptx`/`presentation.pdf`/`preview/slide-XX.png`、contact sheet 与模板副本；v6 另写页级 `evidence_map.json`、`audit.json`、`slide_diff.json`、`mainline.json`、`provenance.json`、`slide_plan.json`、`gold.json` 副本、`source/` 源文副本与 `run.log`；官方 7 字段合同自动填 `editable_source/export_artifact/content_map/compliance_checks/exceptions`，语义键按别名表映射，吸收 `workorder_report.json`，写 `deliver_manifest.json` 并做合同校验 | 写交付目录 |
| `contract.py` | 校验 `result.json` 的 `case_id`、`output_contract` 字段/类型/枚举/NaN、交付路径存在；支持顶层字段名列表、JSON Schema、`fields`/`required_fields`、普通映射；`--strict` 把空占位当错误；`--scaffold` 写骨架 | 写报告 |
| `scripts/bench.py` | 旧版 10 项机械基准（基线 vs Skill） | 写基准目录 |
| `scripts/bench_v3.py` | 旧版回归 + 6 个 v3 新场景 + 10 个负向探针 | 写基准目录 |
| `scripts/bench_v4.py` | v4 合同/交付、自由图片槽、字体审计、原生表格编辑、扫描与负向探针 | 写基准目录 |
| `scripts/bench_v5.py` | v5 官方 7 字段合同、规范文件名、slide-workorder 执行/拒绝/越界/缺页脚、自然语序、原位编辑与无工单 create 回归 | 写基准目录 |

## 2 标准命令序列

设 `K=/skills/weekly-skill`，工作目录 `/app/work`，输入 `/input/case.json`：

```sh
# 1) 输入发现与选项草稿
python3 -B "$K/case_scan.py" /input/case.json --out options.json --report case_scan.json
# 查看并修订 options.json；将实际模板/文档/起始稿复制或写相对路径到 /app/work

# 2) 模板、起始稿与文档索引
python3 -B "$K/deck.py" inspect template.pptx inspect.json
python3 -B "$K/deck.py" inspect start.pptx start_inspect.json
python3 -B "$K/deck.py" index paper.pdf pages.json
python3 -B "$K/deck.py" figmap paper.pdf figmap.json fig_previews/   # 可选：需从 PDF 裁图时

# 3A) 跨模板迁移草稿（有起始稿）
python3 -B "$K/migrate.py" inspect.json start.pptx pages.json options.json plan.draft.json gold.draft.json --report migrate_report.json

# 3B) 从论文新建草稿（无起始稿）
python3 -B "$K/scaffold.py" pages.json inspect.json options.json plan.draft.json gold.draft.json

# 3C) 原位编辑（含表格单元格）：直接按 inspect.json 写 mode:"edit" 的 plan.json

# 4) 人工/Agent 逐页修正后保存为 plan.json、gold.json

# 4.1) 有工单时：先分类与执行，生成 workorder_report.json 与 plan.effective.json
python3 -B "$K/workorder.py" --case /input/case.json --plan plan.json \
  --effective-plan plan.effective.json --out workorder_report.json
# 若报告有 done 且写出 plan.effective.json，后续统一用 plan.effective.json；
# 若 needs_human，打开报告后人工在 plan 中处理，不要假定已执行。

# 5) 构建 + 继承审计 + 渲染 + 独立复核（工单生效时把 plan 换成 plan.effective.json）
python3 -B "$K/adapt.py" apply plan.json v1
python3 -B "$K/adapt.py" check plan.json v1
python3 -B "$K/preview.py" plan.json v1 proof
python3 -B "$K/review.py" gold.json v1/talk.pptx review proof/talk.pdf

# 6) 最终交付与严格合同（有工单时加 --workorder-report workorder_report.json）
python3 -B "$K/deliver.py" /input/case.json plan.json v1 proof /app/output --review review
python3 -B "$K/contract.py" /input/case.json /app/output/result.json --output-dir /app/output --report /app/output/contract_report.json --strict
```

官方 7 字段合同时，`/app/output` 同时生成规范文件 `presentation.pptx`、`presentation.pdf`、`preview/slide-01.png…`；旧名 `talk.pptx`、`talk.pdf`、`previews/slide-N.png` 保留兼容。

无 LibreOffice 时：`python3 -B "$K/preview.py" plan.json v1 proof external.pdf` 检查外部真实导出的 PDF，并复制为 `proof/talk.pdf`；不能提供时不要伪造 `proof`，在 `result.json` 标未渲染，`deliver.py` 会记 `partial`。`deliver.py` 退出码非零时先看 `deliver_manifest.json` 的 `unresolved_required`、`contract.errors`、`errors`、`warnings`。确实只能是部分结果时用 `--allow-incomplete` 并保留 `status:"partial"`；`--no-proof` 仅用于明确不需要 PDF 的场景。

## 3 `options.json`（scaffold/migrate 输入）

| 字段 | 说明 |
|---|---|
| `case_id` | 必填；复制到 plan |
| `mode` | `create` 或 `edit`（`case_scan` 在只有起始稿时输出 `edit`） |
| `base` | 目标模板路径（相对 options/计划目录） |
| `start` | 起始稿路径（migrate 必需；相对路径；`edit` 模式下省略，base 即起始稿） |
| `docs` | `{doc_id: 相对路径}`，支持 PDF 与换页符分隔的 txt/md |
| `audience` | 受众字符串 |
| `seconds` | 总时长秒数（整数） |
| `limit` | 页数上限；`exact` 可选精确页数（`case_scan` 会把 `exact_slides` 等写入 `exact` 与 `limit`） |
| `min_pt` | 最小字号（默认 16；图注/模板本身较小时按实际模板与案例要求设置） |
| `title` / `subtitle` | 可选；封面标题/副标题，标题里的数字必须来自引用 |
| `roles` | scaffold 选页角色顺序，如 `["result","method"]`；默认 context/method/result/result/limitation/conclusion |
| `selected` | scaffold 精确选页列表：`{"doc","page","quote","role","kind","layout"?, "figure"?}` |
| `figures` | figmap JSON 路径；scaffold 按页匹配图注候选并生成 picture 字段（先看预览） |
| `style`（plan） | 可选，按 `master/layout/ph:N` 或 `master/layout/box:name` 校验 PDF 实际字体/颜色/pt |

`case_scan.py` 只生成候选：若模板/起始稿缺失、多个候选歧义，检查 `case_scan.json` 的 `missing`、`ambiguous_pptx`、`ambiguous_docs`、`files`（含 `sibling:true` 的未点名同目录候选）、`template_slide_count` 与 `notes`，按 `task.md` 确认后再规划。

## 4 `plan.json` 字段与边界

顶层：`case_id`（字符串）、`mode`（`create|edit`）、`base`、`docs`、`audience`、`seconds`、`limit`、`min_pt`、`slides`；精确页数 `exact`。`start` 路径、`start_hash`（`adapt.py scan` 的 sha256）、`routes`（覆盖 scan 的 `objects` 所有键）用于起始稿血缘；`samples` 只用于明确授权删除的整份模板样页；`footer`/`skip_footer`、`style` 见下。

每页：`layout:[m,l]`、`seconds`、`claim`、`sources`、`fields`、`explain`、`boundary`、`transition`；可选 `role`、`boxes`+`fallback_reason`、`picture`/`pictures`。

- `sources` 每项必须含 `doc/page/locator/quote/kind`；`page` 为一基，`locator` 与 `quote` 必须出现在所引页的文本中（NFC/空白归一）。`kind` 枚举：`context,method,schematic,measured,simulation,prior,limitation,interpretation,theory,metadata`。
- 字段：`slot` 为 `ph:<placeholder idx>`、`box:<name>` 或 `edit` 模式下的 `id:<shape_id>`；`text` 与 `paras` 二选一；`paras` 是非空单行字符串列表；`refs` 为本页 sources 下标；`locks` 列全部需保留的量/单位/图号；`result:true` 仅用于 measured/simulation/theory 定量结果。`cell:[r,c]`（一基）只用于原生表格单元格，必须配 `id:<shape_id>`；`before` 填旧单元格文本。继承审计记 `binding:"native_object"`。
- `claim` 必须是某字段可见文本（多段时可为某一段）；`explain/boundary/transition` 必须非空且不与任何字段全文重复。三句中的数字必须被本页 sources 引文支持。
- 自由文本框：字段 `slot:"box:NAME"` 必须在页级 `boxes` 中给出 `{"NAME":{"box_pt":[x,y,w,h]}}`（左上原点，pt），页级还给 `fallback_reason`。自由框会生成原生文本框，`inheritance.json` 标记 `binding:"free", inheritance_loss:true`。禁止与固定槽、页脚或已有槽重叠。
- 图片：`picture`/`pictures` 项：`slot` 通常是模板 PICTURE 占位符 `ph:N`；`caption` 必须与某可见字段全文完全相同；`ref` 指向图注 source，其 `locator` 必须出现在 caption；PDF 裁取需 `rect:[x0,y0,x1,y1]`（无旋转页、PDF pt、左上原点，`page.rect.contains(rect)`）；起始稿复用需 `start_page`（一基）与 `shape_id`（`inspect` 的工具 shape id），计划同时有 `start`；多图用 `pictures` 列表，所有图注均需可见字段。模板没有 PICTURE 占位符但必须保留图时，用自由图片槽 `"slot":"picbox:NAME"`，同样在页级 `boxes` 给 `box_pt` 并写 `fallback_reason`；图片等比居中放在该区域、不裁切，不占普通文本框；审计记 `binding:"free", inheritance_loss:true`，并与其它托管槽/页脚不重叠。
- `edit`：`base` 页数必须与 plan 相同；字段加 `before`（旧全文，多段落包含换行），页加 `before_notes`；`routes` 若存在需覆盖 `start` 对象（edit 可不填 start/routes，除非需要证明血缘）。脚本拒绝修改未列对象，并检查未命中对象 XML 不变、文本框不移动；原生表格对象（`id:N`+`cell`）只改目标单元格，其他单元格保持不变。
- `samples`：仅当整份模板页面均为可删样页且题面明确授权时；`sha256` 为 `inspect.json.sha256`（即 `base` 文件哈希），`pages` 必须是从 1 到模板页数的完整连续列表，`authority` 写题面授权位置；含分节/自定义放映/必留内容时不可用。
- `footer`：`{"FOOTER":"文本","SLIDE_NUMBER":"{n}"}` 仅在 create 模式且模板有对应占位符时克隆并写入；`skip_footer:[页号...]` 跳过指定物理页；改页序后重跑；模板已有固定页脚时不要重复加。
- `style`（可选）：键 `"母版/版式/ph:N"` 或 `"母版/版式/box:name"`，值 `{"fonts":["Arial-BoldMT"],"colors":["102040"],"pt":28}`；字体名取 PDF 去子集前缀的名称，颜色六位大写 RGB；实际值来自模板和指定环境，用于 `preview.py` 报警。

## 5 `gold.json`（复核表）

顶层：`template`、`docs`、`seconds`、`required`（必备角色列表）、`pages`。每页：`claim`、`seconds`、`layout`、`roles`、`evidence`（每项 `doc/page/locator/quote/kind` + `keep` 必须显式出现在成稿的短片段 + 可选 `panel`）、`acceptable`（可接受改写/范围）、`uncertainty`、`cue`（只应出现在讲者备注、绝不能出现在页面可见文本中的提示词）、`forbid`（禁止残留的旧字符串）。`review.py` 会检查模板 parts 未被改、PDF 页数/字形/文本/字体、证据引文与 locator、cue、forbid、备注三句独立性。`gold.json` 必须由原材料独立摘取，禁止从成稿反推。

## 6 输出与验收文件

| 文件 | 来源 | 内容 |
|---|---|---|
| `v1/talk.pptx` | adapt apply / deck build | 真实模板生成或原位编辑的可编辑稿 |
| `v1/evidence.json` | deck verify | `case_id/audience/source_hashes/base_sha256/plan_sha256/deck_sha256/slides/sources/notes/boxes_emu/pictures` |
| `v1/inheritance.json` | adapt audit | `start` 血缘与 routes、每页版式链、占位符 idx/type、槽位框、`binding:placeholder|free|native_object`、`inheritance_loss`、字体/色板、页脚 |
| `proof/talk.pdf`、`proof/slide-N.png`、`proof/render.json`、`proof/font_report.json` | preview | 真实渲染、逐页 flags、文字/字体/字号/颜色、溢出、图片区域误差；字体声明 vs 实际/嵌入/替换 |
| `review/review.json`、`review/speaker.md`、`review/NNN.png` | review | 独立复核结论与逐页讲稿 |
| `/app/output/talk.pptx`、`talk.pdf`、`slides.json`、`notes.md`、`evidence.json`、`inheritance.json`、`render.json`、`font_report.json`、`previews/slide-N.png`、`contact_sheet.png`、`template.pptx` | deliver | 最终交付包：可编辑稿、真实导出、页级证据、来源与继承记录、字体报告、逐页预览、总览图、模板副本 |
| `/app/output/evidence_map.json`、`audit.json`、`slide_diff.json`、`mainline.json`、`provenance.json`、`slide_plan.json`、`gold.json`、`run.log`、`source/` | deliver（v6） | 可复算追溯层：页级证据映射（五道闸门 citation_exists/quote_grounded/number_provenance/unit_integrity/schematic_not_shown_as_data，状态仅 pass/fail/not_applicable/not_measured）、`all_pass` 字面布尔审计、计划 vs 实际逐槽比对、论文主线分桶、模板/plan/deck/源文 sha256、实际执行 plan 副本（docs 路径重写为 `source/` 副本）、gold 副本、运行日志与源文副本 |
| `/app/output/result.json`、`deliver_manifest.json`、`contract_report.json` | deliver + contract | 按 `output_contract` 的最终结构化结果、交付清单/校验摘要与严格合同报告 |

`result.json` 至少保留：`case_id`、可编辑 PPTX 路径、`slides.json`/页级证据、`notes`/讲稿、`status`、`summary`、`limitations`、未完成/不确定项；所有路径相对输出根目录（或 `/app/output/...`），真实存在。**官方 7 字段合同**（根字段 `case_id,status,editable_source,export_artifact,content_map,compliance_checks,exceptions`）会自动写入：`editable_source` 指向 `presentation.pptx` 并带 bytes/sha256/format/editable；`export_artifact` 指向 `presentation.pdf` + `preview/slide-01.png…` 并带 renderer/render_status/font_embedding_ok/fonts_not_embedded；`content_map` 每页有 role/support_level/layout/claim/locators/evidence_count/notes_chars/preview；`compliance_checks` 每条有 check/status/severity/detail；`exceptions` 每条 item/reason/impact；`status` 为 `ok` 或 `partial`（旧自定义合同保留 `complete/partial`）。`deliver.py` 根据 `output_contract` 填确定值，不认识的必填字段写入 `deliver_manifest.json.unresolved_required` 并返回非零；`status` 只有在真实渲染存在、PDF/PPTX 哈希一致、页数一致、无 flags/缺字、合同通过且无未解析必填项时才写 `ok`/`complete`（若合同有枚举则使用其允许值）。`deliver.py` 支持常见别名（`deck/pptx/presentation`、`pdf/rendered_pdf`、`slides` 字符串/对象数组、`notes/speaker_notes`、`evidence`、`inheritance`、`render`、`font_report`、`preview`、`contact_sheet`、`template`、`manifest`、`output_*`/`*_pptx`/`*_pdf` 等）；v6 起另覆盖语义键 `evidence_mapping/page_evidence_map`（→`evidence_map.json`）、`slide_plan/outline`（→`slide_plan.json`）、`audit/audit_report`（→`audit.json`）、`logs/run_log`（→`run.log`）、`result_metadata/metadata`（→result.json 元信息对象）、`provenance`（→`provenance.json`）、`change_records/deck_history`（→`deliver_manifest.json` 账本）、`mainline/storyline`（→`mainline.json`）、`slide_diff/diff_report`（→`slide_diff.json`）、`gold/page_gold`（→`gold.json`，缺失时不返回）、`source`、`speaker_notes_mapping`、`errors`，并按合同声明类型返回文件路径字符串或可复算对象；`contract.py` 支持 JSON-Schema `properties/required`、字段名列表、`fields` 列表/字典、`required_fields`、`required` 列表/字典等形状，检查字段存在、基本类型、枚举、NaN/Infinity 与交付文件存在性（嵌套对象内的路径串也按输出根解析，因此 deliver 会把源文复制到 `source/` 并把 plan/gold 视图中的 docs 路径重写到副本）。`--scaffold` 只生成占位骨架，不代表通过。`deliver_manifest.json` 记录 `status`、`checks`、`contract`、`unresolved_required`、`errors`、`warnings`、文件列表与哈希。

## 6.1 工单 `slide-workorder.json` 策略

- 发现：`case_scan.py` 的 `workorder` 字段；`workorder.py` 还会按 `case.json` 的 `workorder`/`slide_workorder` → `artifacts/` → case 目录 → 父目录 → `input/` → `materials/` 查找 `slide-workorder.json` / `slide_workorder.json` / `workorder.json`。
- 解析：支持 JSON 列表 `[{id,text}]`、对象列表/字典，以及带编号的 Markdown/纯文本行；每条必须有 id 与 text，缺失 id 自动补 `Wxx`。
- 落点：封面副标题（`ph:1` 或实际 subtitle 占位符）、`第 N 页标题改为 X`（按 layout 的 TITLE/CENTER_TITLE 占位符或 edit 起始稿实际 shape id）、整册页脚（`footer.FOOTER`，所有非 skip 页必须有 FOOTER 占位符，否则 `needs_human`）。修改已有字段时保留 `before`、清除 `paras/locks`、标 `workorder:true`；若 claim 等于旧字段文本则同步 claim；缺失字段时新增字段（edit 带 before）。
- 分类：`done`（已改，before/after/target 齐全）、`refused_by_policy`（压字号硬塞、拉伸图/图表、删限定语、跳过核验、伪造结果等）、`not_applicable`（页码越界）、`needs_human`（备注/图注/局部页脚/无对应占位符/无法解析）、`unreadable`（文件存在但无法解析）。前三种为终态；`needs_human` 不能假装完成，需人工在 plan 中改后再交付并在 `exceptions` 如实记录。
- 报告：`workorder_report.json` 顶层 `found/source/case_id/slide_count/items/summary/applied/effective_plan`；`deliver.py` 自动发现 plan 同目录报告或 `--workorder-report` 指定，复制进输出并在 `result.json` 的 `exceptions/compliance_checks` 记账。

## 7 常见错误与处置

| 现象/报错关键字 | 含义 | 处置 |
|---|---|---|
| `quote absent on cited page` / `locator absent` | 引文或定位不在所引物理页 | 回原文重新摘录；检查页码/文档键/换页符；不要改写原句冒充 |
| `unlocked number` / `unsupported literal` | 数字未进 locks，或锁值不在引文 | 补 `locks` 并确认引文含该量；不支持的数删除或改引文 |
| `claim must be visible` / `claim missing` | 主张不在任何字段全文/段中 | 改字段文本使其精确包含 claim，或改 claim 为字段原文 |
| `missing or copied notes` | 备注为空或照抄页面文本 | 写独立解释、边界、过渡三句 |
| `duplicate target slot` / `unknown target` | 同槽多字段或 routes 指向不存在槽位 | 合并字段到 `paras` 或拆页；按 `inheritance.json`/plan 改 routes |
| `free box needs fallback_reason` / `free box geometry` | 自由框缺原因或 `box_pt` 非法 | 补页级 `fallback_reason` 与四元正数 `box_pt`；避免重叠 |
| `free picture geometry` / `free picture needs fallback_reason` / `free picture distorted` / `free picture outside its box` | `picbox` 缺几何/原因、比例失真或越界 | 补 `boxes.NAME.box_pt` 与页级 `fallback_reason`；`picbox` 自动等比居中，检查是否与文本框重叠 |
| `picture requires PICTURE placeholder` / `picture distortion/crop` | 图未绑 PICTURE 槽或裁切/变形 | 换图片版式；或用 `picbox:NAME`；用原图比例、完整 rect；不裁关键区域 |
| `table cell must be [row,col] 1-based` / `table cell edits target a native shape id` / `before text mismatch` | 表格单元格字段格式或旧值不符 | 用 `id:<inspect shape_id>` + `cell:[r,c]`（从 1 起），`before` 写旧单元格文本；只在 edit 模式 |
| `slot outside slide` / `overlapping managed slots` | 槽位出界或托管槽重叠 | 换版式/缩小图框/重新选槽；不改模板母版 |
| `BASE must be matched starting deck` / `originally changed` | edit 页数/模板不匹配，或改了未授权对象 | 用相同页数起始稿作 base；只改计划列出的槽 |
| `starting deck changed` / `incomplete source coverage` | 起始稿哈希变或 routes 漏对象 | 重新 `adapt.py scan` 更新 start_hash，补全 routes 或写授权 omit |
| `authorize template sample pages individually` | 模板有页但未显式授权删除 | 按题面写 samples 全量页+sha256+authority；或改用 edit/保留模板 |
| `layout/master/theme relationship mismatch` | 版式链不是真实目标模板 | 重建 plan 使用真实模板母版/版式索引，不复制旧版背景 |
| `review flags`（preview 非 0） | 渲染文字/字号/溢出/图片/字体（`style` 声明）异常 | 打开 `proof/render.json`、`slide-N.png` 定位；修 plan 后同槽全册重跑 |
| `deliver.py` 退出非零 / `unresolved_required` / `referenced file does not exist` | 合同必填字段未知/路径不存在/渲染不完整 | 看 `deliver_manifest.json`，补真实字段或修产物；不要在未知字段里编造值；部分结果用 `--allow-incomplete` 并保留 partial |
| `Office renderer absent` | 环境无 LibreOffice | 用目标软件真实导出 PDF 作为 `preview.py` 第 4 参数；否则标未渲染，不伪造 |

## 8 模板准备与维护

- 模板应是真实 `.pptx`：可编辑标题/正文/图注/PICTURE 占位符、母版/版式/主题可查；不要把旧稿整页截图当模板，也不要在脚本外改母版模板后不复跑哈希。
- 多母版/多版式模板先 `inspect` 看 layout 名称、母版号、占位符类型/idx 和几何，再在 plan 选 `layout`；缺槽优先同母版兼容版式。
- 字体缺失时在 `preview.py` 的 `render.json.font_audit`/`font_report.json`/`style` 中核对实际替换，并在结果中记录；不要把字体文件嵌入提交包（提交包只收文本）。
- 维护：修改脚本后运行 `python3 -B scripts/bench_v3.py --out <new_dir>` 与 `python3 -B scripts/bench_v4.py --out <new_dir>`，确认旧版 28/28、v3 新场景 30/30、负向 10/10、v4 46/46；更新 `assets/bench_report.json`、`assets/bench_report_v4.json` 与 `references/benchmark.md`，不得写入与本机不符的数字。