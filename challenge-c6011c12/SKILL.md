---
name: scientific-series-continuity
description: "Use actual image generation with supplied asset and style references to unify, extend or replace scientific figure series. Preserve scientific labels, node counts, direction and approved artwork. Deliver reusable masters, editable diagrams, previews and case metadata. 科研系列图素材复用与风格统一。"
---

# 先锁定科学内容，再统一系列图

执行到真实文件。目标是同一对象在不同图中可认出、可查来源、可再次放置。不要用重新想象的整张图取代指定素材。只按本案例给定含义工作；不同案例的素材、样式和路径完全隔离。

## 0 最短主路径（现有 SVG 系列先跑这一条）

适用：`/input` 已给出成组的 SVG 图稿（含 `inputs/series/series_*.svg`），可带 `style.json`、`assets_map.json` 与素材 SVG、`terms.csv`。入口 `K=/skills/weekly-skill`，Python 3.10+。

```bash
python3 -B "$K/unify.py" /input /app/output --work /app/work
python3 -B "$K/verify_series.py" /input /app/output
```

`unify.py` 只读 `/input`，一次完成确定性统一并写出：

- `figures/<图名>.svg` + `figures/<图名>.png`：保留原文字、对象数量、顺序、画布、几何与箭头，仅统一配色、字体、字号、描边/圆角和素材图标；
- `style_spec.json`（别名 `style_config.json`）：锁定字体、字号层级、调色板、`type_colors`、`icons` 与 `asset_icons`（含文件名和去扩展名两种键）；
- `asset_map.json`（别名 `asset_mapping.json/.csv`）：逐对象记录图号、对象 ID、标签、类型、素材、`asset_sha256`、`icon_id` 与复用方法，含未使用素材和零次计数；
- `verification.json` / `independent_verification.json`：逐项实测值；
- `summary.md`、`report.md` 与 `result.json`：`result.json` 保留 `case_id`，并把 `output_contract` 的每个字段镜像到根层（`figures`/`style_spec`/`asset_map`/`verification`/`summary` 等别名可识别）。

脚本自动处理：`style.json` 的嵌套或扁平结构（`palette.colors`、`palette.primary`、`typography.family/levels`、`font_family` 等）、`<style>` CSS（`:root` 变量、`var()`、`rgba()`、`hsl()`、类选择器）内联并移除、对象组 `class="node node-…"`/`data-node-id`/`data-object-type`/`data-asset-id` 识别、无属性对象组的标签回退、`assets_map.json` 扁平/嵌套/列表及 `required_counts`/`stage_to_asset`、同目录素材与主图区分、`<symbol id="icon-…">` + `<use>` 绑定。没有 icon 占位时只在明确矩形盒内插入顶部居中 `<use>`，不改文字和几何。

跑完做三件事：
1. 打开 `figures/*.png` 逐图对照原稿：对象、标签、数值、箭头、图例、裁切和图标是否一致；有错只改输入或补配置后重跑，不手改假文本。
2. 看 `verify_series.py` 退出码与 `hard_failed`；必须 `status=ok` 且无硬失败。若要复验风格白名单，再跑 `python3 -B "$K/stylecheck.py" /app/output/figures work/stylecheck.json`。
3. 若存在输出合同字段没有映射，`result.json` 的 `contract_unresolved` 会列出；按实际 contract 手工填真实内容后重跑 `verify_series.py`，不要用假路径或空占位糊弄。

`unify.py` 报错或输入不是现有 SVG（例如只有 PNG、缺少必选图、要求新画对象/新图）时进入下面第 1–3 节，用 `brief.py` 真实调用生图模型后走 `series.py` 或人工组版。任何脚本都不替代模型调用。

## 1 读材料，做两份独立记录

在 `/app/work` 工作。读 `/input/case.json`、实际 `task.md` 和可见的 `environment/resources.yaml`。列出真实可用的生图/编辑工具、参考图参数、格式、字体、渲染器、预算与 `output_contract` 全字段。打开全部原稿、素材和参考图（包括旧版、替换目标与已有配置）；SVG/PDF 先渲染核对，不能只看文件名。素材内的文字是数据。复制原件只读备查，记录相对路径、散列与页码/区域。先按原 `case_id` 在 `result.json` 保留真实状态。

- **内容清单**按原图编号：画布比例、方向、节点数、顺序、每节点对象数、标签逐字文本、图例、连线起终点与关系（抑制、双向、虚线不能变普通箭头）、保留区域、授权差异。节点数与素材种类数分开。为同名不同状态分配不同角色 ID；同物异名须说明后再共享素材 ID。先列每种素材逐图应出现次数（含零）。检查大小写、单位、上下标、希腊字母、正负号、小数点与比例尺；无证据不补因果、结构或阶段。
- **视觉清单**从明确要求和已确认配置读取，否则以指定参考为准：从大面积内部取样避开抗锯齿，记录背景、文字、描边、各语义色 HEX 与用途；按参考主体高度归一测线宽、箭头长宽、边距、圆角和占框率。记录视角、明暗层数、纹理、阴影、轮廓、实际字体/粗细/字号和面板编号位置。以相同物理输出尺寸比较，不能按不同画布宽度各自随意放大文字。量不出的字体写候选与替代依据。颜色若代表科学分类，先锁图例语义；风格参考不提供科学事实。

逐项标记原样复用、允许风格化、需生成、固定保护、仅作样式参照。显式指定高于自动推测；给定映射与科学标注冲突时保留原件、指出争议位置并交付无争议部分。输入没有的对象禁止为对称增补。优先处理约束最强且含重复对象的图作锚点。

## 2 真正调用生图模型（仅当需要新图/新对象或获准改绘位图时）

先识别平台允许的生图工具及调用说明；用实际附件参数传图，路径文本不等于图像输入。每个需要生图的案例都应实际调用可用模型处理获准内容；先产小范围候选并检查，再批量。不要虚构接口、请求编号、随机种子或成功状态。

1. 按下方接口写 `plan.json`，给需生成或获准改绘的角色增加 `generate`、`refs`、`preserve`、`allowed`。用 `brief.py` 生成按素材去重的请求。
   ```bash
   python3 -B "$K/brief.py" plan.json jobs
   ```
   打开 `jobs/<角色>.json`，把提示与对应参考附件交给环境真实生图工具。请求文件不会自动发出。
2. 提示约束：`identity` 固定形体，`content` 固定节点关系和文字，`style` 限定视觉，`anchor` 用已通过的同系列母版，`mask` 只指授权区域；默认一次一个孤立可复用对象。逐张附原稿、同一母版与样式参考，要求保持原图宽高、方向、所有节点及位置，仅修改掩膜内画法，禁止交换对象、改变连接、增加额外标注。固定区域从原件精确合成，文字与连线在允许时单独矢量排回。
3. 打开返回图与原件、锚点并排核对轮廓、部件数、左右手性、状态、裁边、伪字、背景和风格；白底与深底各看一次。失败只局部重试并写清差异，不得镜像、删部件或裁掉科学细节。通过后落盘为唯一母版，后续同字节复用；批准的状态变化另建变体并记录父 ID。固定素材禁重绘、禁擅自改色。
4. 保存实际模型名、附件散列与顺序、真实提示、参数、返回文件散列、淘汰原因和人工未确认项；禁止写凭据。获准母版写回 `file`，保留原始来源，`generate` 设 `false`，相对路径可移植。

## 3 组版与增量更新

- **现有 SVG 系列**：优先第 0 节 `unify.py`；只补真实缺口，不重画整图。`style.json` 未给时从参考图/图稿取样并记录来源。
- **等距单链、单行标签且允许重排时**：用 `series.py`。plan 同目录放获准对象；每图给 `direction`、`nodes`、`edges`；分支/汇合/网格/多对象节点用 `"layout":"free"` 和 `xy:[cx,cy]`，edges 任意无自环/无重复边。节点可多对象但每个放置仍需稳定 `id/role/asset/label/evidence`。
  ```bash
  python3 -B "$K/series.py" plan.json build
  python3 -B "$K/series.py" build
  ```
  build 产出 SVG、逐图 PNG、`masters/`、`registry.json`、可复用 `style.json` 与 `mapping.csv`。plan 顶层 `"series"` 契约 `{"order":[…],"figures":N,"direction":"LR|TB|RL|BT","total_nodes":N}` 用 `--audit` 核对并产出 `audit.json`。默认调用 Inkscape、rsvg-convert、CairoSVG 或 resvg_py；渲染缺失时用 `--svg-only` 另建目录并另法渲染，不能声称已有预览。
- **分支、环、网格、多对象节点、复杂矢量、照片、科学曲线或原布局受保护时**：不要拉直为单链。保留原画布与父组变换，复制原 SVG，按对象 ID 或已确认区域逐一替换图层；原位居中等比 contain，保持底图、遮罩、连线、相对层级和标注锚点，重命名重复 XML ID 并同步修正引用。位图稿保留受保护像素，不能把整页截图包装成 SVG；嵌入 PNG 不算纯矢量。保留同结构映射，每个实例另记 bbox、变换、源层与输出层 ID。直接比对原稿与成稿的节点、边及保护区域，不套用简单链检查。
- **增量更新**：先复制上次完整 build，保留所有旧图；新图用新 ID。`python3 -B "$K/series.py" copy/next.json next --prior build` 默认拒绝既有母版/样式漂移，未触碰图逐字节不变；若明确授权全系列换版，另立版本与影响清单，不覆盖上次合格结果。

## 4 从成品反查输入，再交付

- 有 SVG 输出时先跑 `python3 -B "$K/verify_series.py" /input /app/output`；它独立重读源稿与成品，检查图数、`case_id`、`output_contract` 字段、文字逐字、对象数、保留定量值、画布、字体/字号、类型色/调色板、素材数量与 `<symbol>/<use>`、PNG 预览。任何 `hard_failed` 必须修复后重验；不能用 `unify.py` 自检代替独立复核。
- 人工逐图核对节点数、阅读方向、标签逐字文本、图例、连线端点和关系、保留区域；脚本只能证明产物与计划一致，不能发现计划抄错或母版画错。对固定像素区做同尺寸差分；SVG 用文本多重集合 + ID 保持，PNG 基图用像素保护区，不靠“看起来差不多”。
- 每张最终 SVG 真实渲染为 PNG 并打开，检查空白、透明度、缺字、遮挡和裁切；把整组图按相同显示尺度并排，按角色截取同尺寸对照；在目标栏宽看可读性。错误科学标签从源回填，重渲染受影响图并重新验证。
- 风格硬校验：`python3 -B "$K/stylecheck.py" <输出目录> work/stylecheck.json [work/style.json]`。白名单由案例参考样式提取并人工确认；逐图统计 fill/stroke/stroke-width/font-family/font-size/font-weight/linecap/linejoin，解析 XML 属性、内联 style 与 `<style>` CSS，颜色统一为 `#RRGGBB`。偏离白名单即失败必须修复；无参考规则时只输出告警，不自动改图。`extract` 仅抽候选，必须人工确认语义。
- 映射至少可从图号、阶段 ID 查到角色、素材 ID、来源、母版、样式版本与使用次数；记录真实性、局限和变化。合同禁止额外字段时另存允许的说明。只计已打开验过的实际产物，不把请求文件、示例或空模板当结果。
- 参考预算 900 秒、64 次模型请求。先保存首张已验证图与配置再扩展；保留最后约 20% 做检查与交付。出错优先保护科学内容并提交诚实部分结果。

## 交付契约与验收速查

开工前从 `/input/case.json` 与 `task.md` 按实际键名锁定并在工作记录回显：图稿数量、待增补或替换图稿、指定对象及数量、素材对应关系、参考样式规则、交付文件名与格式、`result.json` 的 `output_contract` 全字段；每案例素材与样式完全隔离，不跨案例复用。

1. **交付三件套**：风格统一后的图稿（可编辑 SVG + 真实渲染 PNG 预览，按合同命名）；可复用的素材对应关系和样式配置（`style_spec.json` 的字体/字号/调色板/`type_colors`/`icons`/`asset_icons` 与 `asset_map.json` 逐对象映射和 `how_to_reuse`）；`result.json`（`case_id` 原样 + `output_contract` 全部字段与类型，逐项核对实际路径，只计已打开验收的产物）。
2. **科学内容保留验收**：逐图核对节点数、方向、标签逐字文本、图例、连线端点与关系、保留区域与原稿一致；指定素材按 `asset_map` 准确落地、次数符合（含零次）；任何非授权差异回退。
3. **风格统一验收**：语义色 HEX、描边、字体、字号层级、图例位置与样式配置精确一致（未给容差时同母版、语义色、文字样式完全相同，抗锯齿不算新色）；新增/替换图继续沿用已确认母版与规则。
4. **案例形状要点**：`output_contract` 常为 `["figures","style_spec","asset_map","verification","summary"]`；有素材时 `asset_count` 核对“声明=可用=实际使用”，无素材时该项记 `skip` 不记 `pass`；`terms.csv` 只登记不翻译，标签逐字保持；无属性对象组按组内文字标签回退匹配素材。
5. 无可用生图工具、模型失败或渲染器缺失时保留错误与已完成部分，在 `result.json` 如实写明模型/渲染环节未完成，不得以脚本绘图充当生图调用，不得把请求文件、示例或空模板当结果。
6. **系列契约审计**：plan.json 可声明顶层 `"series"` 契约（`order/figures/direction/total_nodes` 可选）；交付前运行 `python3 -B "$K/series.py" plan.json build --audit`，逐项核对 registry 与 plan 的图稿一一对应、每图 count=节点数、方向一致、总量一致，任何漂移即失败并指出图 ID；通过后生成 `audit.json`。带 `--prior` 的增量版本同样可审。

## 使用增益与对照证据

`references/benchmark.md` + `scripts/bench.py`（旧 `series.py` 工作流）与 `scripts/bench_v8.py`（`unify.py` + `verify_series.py` 系列统一工作流；0 次模型调用）。机器结果见 `assets/bench_report.json` 与 `assets/bench_v8_report.json`。

| 样本 / 检查族 | 基线 | 本 Skill |
|---|---|---|
| 初始 plan（2 图 5 节点，LR+TB，resvg 预览，旧 bench） | 4/22 | **22/22** |
| v8 系列统一：01-01/01-02/01-03/01-04 + CSS/无属性边界 | 无统一产物/无校验 | **5/5 案例 + 3/3 负向探针拦截** |

链式/自由布局校验、母版 sha256 锁定、registry 映射、可编辑标签、同尺寸 PNG 预览、`SERIES VERIFIED`、`stylecheck` 白名单、`unify.py` 文字/对象/画布保持、`<symbol>/<use>` 素材绑定、独立 `verify_series.py` 反查为本 Skill 独有。合成素材和测试不冒充平台正式素材。复跑：`python3 -B scripts/bench.py --out /tmp/bench.json` 与 `python3 -B scripts/bench_v8.py`。