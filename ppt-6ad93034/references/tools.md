# 按需工具参数（ppt-6ad93034 / v5）

SKILL.md 正文只列主路径；本文件用于需要对应能力时查阅。所有命令在工作目录运行，Python 入口用 `python3 -B`。

**依赖与版本**：Python 3.10+，`python-pptx>=1.0`、`lxml`、`PyMuPDF`、`Pillow`；真实渲染需要 `libreoffice`/`soffice`（或传入目标软件导出的 PDF）。平台镜像已安装；本地最小安装：`pip install python-pptx lxml pymupdf pillow`。脚本不调用模型、不访问网络、无随机种子。

## 1 生成与模板

### 1.1 `deck.py inspect`
```sh
python3 -B "$K/deck.py" inspect template.pptx layouts.json
```
输出画布尺寸、每个母版/版式的 `master/layout` 索引、版式名、占位符槽位（`ph`、`id`、`kind`、`box`、`text`），以及起始稿每页现有形状。`ph:N` 是占位符 idx；`id:N` 是 shape_id。`create` 要求模板 0 页；`append` 用于已有样例页模板或向已有起始稿追加新页；`edit` 用于按页重填起始稿。

### 1.2 `deck.py index` 与 `mergeindex`
```sh
python3 -B "$K/deck.py" index paper.pdf pages.json
python3 -B "$K/deck.py" mergeindex main=p1.json suppl=p2.json pagesM.json
```
`index` 支持 PDF 及带换页符 `\f` 的 UTF-8 `.txt/.md`；输出 `[{"page":1,"text":"..."}]`，物理页从 1 起。`mergeindex` 的 `name` 必须与 plan 的 `docs` 键一致。

### 1.3 `deck.py figmap`（v5）
```sh
python3 -B "$K/deck.py" figmap paper.pdf figmap.json previews/
```
扫描每页 `Fig./Figure/图 + 数字` 起始的图注块，优先选图注上方（或下方）邻近的 raster image bbox，否则尝试 vector drawings 区域，再回退到文本区上方候选。输出：
```json
{"pdf":"paper.pdf","pdf_sha256":"...","pages":12,"figure_count":1,
 "figures":[{"label":"Figure 1","page":3,"caption":"Figure 1. ...",
   "rect":[70.0,163.4,525.0,336.6],"method":"raster_image_above",
   "confidence":"high","preview":"fig-p3-1.png","note":"candidate only ..."}],
 "status":"candidates_require_visual_confirmation"}
```
`rect` 为 PDF point、左上原点；`method` 为 `raster_image_above/raster_image_below/vector_drawings_above/text_region_candidate`；`confidence` 为 high/medium/low。**必须打开 preview 和整页渲染确认**后再写入 plan 的 `picture.rect`；低置信度或候选框不准时手动调整或改用页面渲染裁切，不能盲用。

### 1.4 `deck.py scaffold`
```sh
python3 -B "$K/deck.py" scaffold pages.json options.json plan.json
```
`options.json` 最小字段：`case_id`、`audience`、`doc`、`doc_file`、`base`、`limit`、`seconds`、`min_pt`；可选 `exact`、`layouts`（先 `inspect` 生成）、多文档用 `docs`。脚本从页索引抽含数字/图表的句子，按页挑一个候选并生成 plan 草稿；v5 会拆标题槽（`ph:0`，必要时缩短到 76 字符内的结论句）和正文槽（`ph:1` 的完整句），首页封面版式不重复填副标题；若版式没有 `ph:1` 或句子无需缩短则不拆正文。`_scaffold.layout_basis` 记录选择的版式与槽位。草稿的 `kind/result/notes/locks/locator/版式` 必须人工核对后再 `build`。

### 1.5 `deck.py build / verify`
```sh
python3 -B "$K/deck.py" build plan.json out1
python3 -B "$K/deck.py" verify plan.json out1
```
`plan.json` 字段与约束：
- 顶层：`case_id`、`audience`、`mode`（`create|edit|append`）、`base`、`docs`（`doc -> 相对路径`）、`limit`、`seconds`、`min_pt`、`slides`；`exact` 可选。`create` 要求 `len(slides) <= limit` 且 `==exact`；`append` 的 `limit/exact` 是“已有页数 + 新增页数”；`edit` 的页数必须等于起始稿。
- 每页：`layout`（`[master,layout]` 零基）、`seconds`、`claim`（必须等于某个 field 的 `text`）、`sources`（`doc/page/locator/kind/quote`）、`fields`、`explain/boundary/transition`；备注字段不能与任何 field 文本完全相同，备注数字必须出自引用 quote。
- `fields`：`slot`（`ph:N` 或 `id:N`）；`text`（一段，不能含换行）；`refs`（本页 sources 下标）；`locks`（数字/量/图号/方法名，必须出现在 field 且能在被引 quote/locator 找到）；可选 `cell:[行,列]`（一基，原生表格）；可选 `pt`（>=min_pt）；`result:true` 要求引用 `measured/simulation/theory`。`edit` 模式每字段加 `before`（现有文本），每页加 `before_notes`。
- `picture`：`{"slot":"ph:<图片占位符 idx>","ref":<sources 下标>,"rect":[x0,y0,x1,y1],"caption":"<可见图注且包含该 source locator>"}`；`caption` 必须等于某 field 文本且该 field 的 refs 含 `ref`。`rect` 在 PDF 页内，源页不得旋转。
- `chart`（v5，仅 `create|append`）：必须提供 `slot/kind/title/caption/refs/source/data`；`kind` 为 `column/bar/line/pie/doughnut`。`data` 为实际 CSV/JSON 文件路径（相对 plan 目录）：
  - CSV：首行 `类别列,系列1,系列2,...`，每行类别不能为空、数值必须有限；
  - JSON：`{"categories":["..."],"series":[{"name":"S1","values":[1,2]}]}`。
  `source` 必须出现在被引 `sources[i].quote` 或等于 `locator`；`caption` 必须等于某可见 field 的文本，且该 field 的 `refs` 覆盖 chart 的 `refs`；图注字段不能与 chart 同槽位。禁止把数据内联在 plan 或从位图目测。`build` 会创建原生可编辑图表并回读类别/系列/数值（容差 1e-9），`evidence.json` 记录 `data_file/data_sha256/categories/series/shape_id/box_emu`。
- `mode:"append"`：`base` 保留已有页；`slides` 只写新增页的 layout/fields；`verify` 逐字节核对已有页及备注不变；`evidence.json.base_pages` 记已有页数，`slides[].slide` 为全稿实际页码。
- 重叠/越界：verify 校验每个 managed slot、chart、picture 的几何不越界且互不重叠（按外框）。

### 1.6 `deck.py export`
```sh
python3 -B "$K/deck.py" export plan.json out1 delivery result.json [contract.json]
```
要求 `out1` 已通过 verify；写 `delivery/slides.json`（页级 claim/sources/visible/boundary/picture/chart/seconds）与 `delivery/notes.md`。传 `result.json` 时校验 `case_id` 一致；传 `contract.json`（或带 `output_contract` 的 `case.json`）时做键结构检查。`append` 模式会按实际页码输出。

## 2 改稿与结构

### 2.1 `revise.py scan / apply / verify / restore`
```sh
python3 -B "$K/revise.py" scan initial.pptx scan.json
python3 -B "$K/revise.py" apply request.json initial.pptx r1
python3 -B "$K/revise.py" verify request.json r1
python3 -B "$K/revise.py" restore r1 restored.pptx
```
`scan.json` 每个 target 含 `page/area/shape/name/part/box/runs/paras`；`runs` 是该形状内所有 `a:p/a:r` 的扁平顺序（跨段计，`change.run` 用这个下标）；`paras` 每项为 `{para,text,runs,editable}`（`editable` 为 false 表示含 `a:fld`/`a:br`/超链接，或没有文本 run）。notes 也算 target，`area:"notes"`。

`request.json` 必填：`case_id/round/base_sha256/docs/audience/limit/seconds/pages/changes`。`pages` 必须逐页列出、页号从 1 连续，每页写 `role/claim/seconds/boundary/sources`；`claim` 必须能在该页可见文字中找到；`sum(seconds) <= 顶层 seconds`，`len(pages) <= limit`。`sources` 的 `doc/page/locator/quote/kind` 规则同 plan。`changes` 两种写法：
```json
{"page":1,"area":"slide","shape":3,"run":0,"before":"旧 run","after":"新 run",
 "why":"压缩","refs":[0],"locks":["8 ms"],"result":true,"retain":["on the bench"]}
```
```json
{"page":1,"area":"slide","shape":3,"para":0,"before":"整段旧文","after":"整段新文",
 "why":"跨 run 改写","refs":[0],"locks":["8 ms"],"result":true,"retain":["on the bench"]}
```
- `para` 不能和 `run` 混用在同一形状；`before` 必须等于 scan 中该段全文，`after` 写成单段（不能含换行）；目标段必须在非表格 `txBody` 内且有 run、无域/换行/超链接。脚本把 `after` 写入首个 run（保留首个 run 格式）、其余 run 文本清空；不改变 run/段落数量。
- `area:"notes"` 可用 `run` 或 `para`，不参与像素对比。
- 数字锁/未锁数字/`retain`/`correction_reason`/`refs`/`result` 规则与 plan 相同；`apply` 校验包内其他成员逐字节不变、写 `diff.json` 与 `parent.pptx`；`restore` 只从验收目录恢复父稿并核对指纹，输出到新文件（不能覆盖已有文件）。

### 2.2 `revise.py struct`（整页删/调序）
```sh
python3 -B "$K/revise.py" struct ops.json base.pptx r1
```
`ops.json`：`case_id/round/audience/base_sha256/before_pages/ops/expect`；`ops` 为 `{"op":"delete","page":N}` 或 `{"op":"move","from":a,"to":b}`（按当前顺序、一基）；`expect` 是执行后剩余页的原页码顺序。校验通过才落盘，页面载荷/备注/母版保持字节级一致；输出 `talk.pptx` 与 `struct.json`（含 `old_to_new`）。

### 2.3 `revise.py chart`（已有原生图表改值）
```sh
python3 -B "$K/revise.py" chart chart_plan.json base.pptx r1
```
`chart_plan.json`：`case_id/round/audience/base_sha256/before_pages/ops=[{"slide":N,"chart":K,"series":S,"expect":[旧值...],"values":[新值...]}]`；`series` 一基，`expect` 必须与当前值逐项一致（容差 1e-9），否则拒绝且不落目录。产物 `talk.pptx/charts.json/request.json`；`charts.json` 记录前后值、回读与未触及页/母版哈希。

### 2.4 `revise.py picture`（换单图）
```sh
python3 -B "$K/revise.py" picture pic_plan.json base.pptx r1
```
`pic_plan.json`：`case_id/round/audience/base_sha256/before_pages/ops=[{"slide":N,"picture":K,"expect_sha256":"旧图sha","image":"new.png"}]`；`expect_sha256` 必须匹配，`image` 可相对 plan 目录。同图被多处共用、替换图相同或旧 sha 不符即拒绝并保持无输出目录。产物 `talk.pptx/pictures.json/request.json`。

### 2.5 `revise.py map / autofix`
```sh
python3 -B "$K/revise.py" map targets.json pages.json map.json
python3 -B "$K/revise.py" autofix scan.json map.json draft.json fixed.json
```
`map` 给每页候选来源；`autofix` 只修复失效/捏造的 sources 与超时页数，不触碰正文，失败即拒绝。用于起始稿证据不可靠时。

## 3 渲染、像素与合同

### 3.1 `preview.py`
```sh
python3 -B "$K/preview.py" plan.json out1 render1
python3 -B "$K/preview.py" request.json r1 render1
python3 -B "$K/preview.py" original original_dir render0
python3 -B "$K/preview.py" plan.json out1 render1 external.pdf
```
`preview.py` 调用 LibreOffice（或使用传入的真实导出 PDF）导出，逐页 PNG + `render.json`（每页字段文本层检查、字体、页面尺寸、`visual_review:"required"`）。任何字段文本在 PDF 文本层找不到即退出失败；仍需人工打开 PNG 查遮挡、裁切、字体替换。

### 3.2 `revise.py pixels`
```sh
python3 -B "$K/revise.py" pixels r1 old_render new_render pixel_diff.json
```
仅对改稿目录（有 `diff.json`）使用；比较各页受控变化框外像素数，输出 `changed_pixels/outside/missing_visible_change`。notes-only 页期待无可见差异。

### 3.3 `contract.py`（v5）
```sh
python3 -B "$K/contract.py" /input/case.json /app/output/result.json --output-dir /app/output --report contract_report.json
python3 -B "$K/contract.py" /input/case.json --scaffold result_draft.json
```
按 `case.json` 的 `case_id` 与 `output_contract` 校验：支持 JSON-Schema `properties/required`、`fields` 列表/字典、`required_fields`、`required` 列表等形状；检查字段存在、基本类型、枚举、NaN/Infinity；递归检查结果中看起来像交付文件的相对路径是否存在于 `--output-dir`。退出码非 0 表示有错；`--scaffold` 只写未完成骨架，不证明结果有效。

## 4 失败与常见边界

- 所有入口（`deck.py`/`revise.py`/`preview.py`/`contract.py`）失败时在工作目录写 `failure.json` 与 `FAILED.txt`（`status/command/kind/hint/error`），退出码 3；不留下半成品目标目录（输出目录已存在时拒绝）。
- `kind` 与修正方向：`page_limit_exceeded` 改页数/seconds；`template_slot_missing` 用 `inspect` 改槽位/版式；`font_missing` 改字号/字体并重渲染；`source_missing` 补来源或删无据论断；`pdf_encrypted` 要求可读副本；`stale_base` 重新 `scan` 取新指纹；`export_failed` 换新输出目录或提供真实 PDF；`corrupt_file` 检查文件；`rule_mismatch` 按 error 字段改计划；不要原样重试同一命令。
- 模板有样例页/向已有稿追加新页：先 `mode:"append"`（`base` 为真实模板或上一版，`slides` 只写新增页；`verify` 逐字节核对已有页/备注不变）。若任务要求替换样例页，可用 `revise.py struct` 删除后对空模板用 `create`，或 `revise.py` 就地改文字。不要用重建稿冒充起始稿。
- 表格：`revise.py` 的 `run` 可改表格单元格文本（run 索引按全 shape 的文本节点计）；`para` 整段改写不支持表格单元格；无 `run` 的表单元格先用 `python-pptx` 原生工具处理并保留副本。
- 图片：`deck.py` 的 `picture` 只接受 PDF 页内 crop 的权威原图；已有起始稿换图用 `revise.py picture`；位图无法取数时不得编造数值。
- 已知不做/限制：不提供 OCR 引擎、不自动判断科学语义、不保证 LibreOffice 字体与原软件完全一致；`figmap` 的 rect 是候选且依赖 PDF 文本块/图片块结构；`chart` 仅支持上述五种基础类型（不处理组合图/误差线/双轴）。
