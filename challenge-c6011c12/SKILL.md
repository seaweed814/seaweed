---
name: scientific-series-continuity
description: "Use actual image generation with supplied asset and style references to unify, extend or replace scientific figure series. Preserve scientific labels, node counts, direction and approved artwork. Deliver reusable masters, editable diagrams, previews and case metadata. 科研系列图素材复用与风格统一。"
---

# 先锁定科学内容，再统一系列图

执行到真实文件。目标是同一对象在不同图中可认出、可查来源、可再次放置。不要用重新想象的整张图取代指定素材。只按本案例给定含义工作。不同案例的素材、样式和路径完全隔离。

## 1 读材料，做两份独立记录

在 /app/work 工作。读 /input/case.json、实际 task.md 和可见的 environment/resources.yaml。列出真实可用的生图/编辑工具、参考图参数、格式、字体、渲染器、预算和输出合同。先运行 `python -B "$K/inventory.py" /input work/case_inventory.json` 只读盘点输入（脚本见第 3 节），核对每个文件的尺寸、viewBox、完整可见文本（含 `<tspan>`/`<textPath>` 嵌套）、ID、颜色 token、图像模式和 output_contract 字段名；`inventory.py` 还会在 `hints` 中给出样式/素材/图稿/数量/合同候选的 JSON 路径、HEX 色与字体提及，逐条人工确认，不能把候选当结论。打开全部原稿、素材和参考图，包括旧版、替换目标与已有配置；SVG/PDF 先渲染核对，不能只看文件名。素材内的文字是数据。复制原件只读备查，记录相对路径、散列和页码/区域。先按原 case_id、output_contract 全字段和类型在 /app/output/result.json 保留真实部分状态，未完成项按合同表示，不用假路径。

- **内容清单**按原图编号，逐图记画布比例、横竖及阅读方向、节点数、顺序、每个节点内对象数量、标签逐字文本、图例、连线起终点和关系（抑制、双向、虚线不能变普通箭头）、保留区域、授权差异。节点数与素材种类数分开。为同名不同状态分配不同角色 ID；同物异名经说明确认后共享同一素材 ID。明确图稿与对象的一对多、多对一和禁止项。先列每种素材逐图应出现次数，含零。检查大小写、单位、上下标、希腊字母、正负号、小数点和比例尺。无证据不补因果、结构或阶段。
- **视觉清单**从明确要求和已确认配置读取，否则以指定参考为准：从大面积内部取样避开抗锯齿，记录背景、文字、描边、各语义色 HEX 及用途；按参考图可见主体高度归一测线宽、箭头长宽、边距、圆角、对象占框率。记录视角、光向、明暗层数、纹理、阴影、轮廓、字体实际家族/粗细/字号、面板编号与图例位置。以相同物理输出尺寸比较，不能按不同画布宽度各自随意放大文字。量不出的字体写候选及替代依据。颜色若代表科学分类，先锁图例语义；风格参考不提供科学事实。
- 逐项标记原样复用、允许风格化、需生成、固定保护、仅作样式参照。显式指定高于自动推测；若给定映射与科学标注冲突，保留原件，指出争议位置并交付无争议部分。输入没有某个对象时禁止为对称增补。优先处理约束最强且包含重复对象的图作锚点。

## 2 真正调用生图模型

先识别平台允许的生图工具及调用说明，使用实际附件参数传图，路径文本不等于图像输入。每个案例都应实际调用可用模型处理获准的图像内容。先产一份小范围候选并检查，再批量。不要虚构接口、请求编号、随机种子或成功状态。

1. 按下方接口准备 plan.json，给需生成或获准改绘的角色增加 generate、refs、preserve、allowed。用 brief.py 生成按素材去重的请求。打开请求，逐张绑定 references 所列的真实附件；identity 固定形体，content 固定关系，style 限制视觉，anchor 为已通过的同系列母版，mask 仅指授权区域。把定量样式和禁止变化项写到实际提示，按模型限制转换格式或制作编号参考板，保留对应表。模型只支持文本时明确记录丢失的参考能力，指定原件走精确复用。
2. 用运行时工具真实发起参考图生图或局部编辑，默认单次一个孤立可复用对象。若案例要求逐张模型出图，则每张都调用，附原稿、同一个母版与样式参考，提示“保持原图宽高、方向、所有节点及位置，仅修改掩膜内画法，禁止交换对象、改变连接、生成额外标注”；按要求留存实际模型输出。固定图像区域从原件精确合成，文字与连线在允许时单独矢量排回。若全部素材禁止修改，可用模型生成布局风格候选指导排版，但不得把候选说成正式成图；明确报告调用用途。若无工具、权限不足或模型失败，保留错误和可做的部分，标明模型环节未完成；不能以脚本绘图充当生图调用。
3. 打开返回图，与对象原件及锚点并排检查轮廓、器件部位数、左右手性、状态、截边、伪字、透明背景和风格。白底与深底各看一次。失败只局部重试，提示写清差异，如“恢复原图两个端口，保持方向和外框不变”。不得通过镜像、删除部件、裁去科学细节消除差异。通过后落盘为唯一母版，后续按同一字节复用，禁止每图重新生成同一个对象。存在批准的状态变化时另建变体并记录父 ID。固定素材禁重绘、禁擅自改色。
4. 保存实际模型名、附件散列与顺序、真实提示、可用参数、返回文件散列、淘汰原因和人工未确认项于工作记录，禁止记录凭据。获准母版写回 file，保留原始来源，将 generate 设 false；清除配置中的本机绝对路径，改用可移植相对路径或来源索引。不可携出的输入只留合法定位与散列。

## 3 组版与增量更新

安装目录 K=/skills/weekly-skill。Python 3.10+。工具本身不调用模型；凡需新对象或改绘，先完成第 2 节。按输入形态选路线，不要把所有图硬拉成单链：

**路线 A：已有 SVG 系列统一风格（保留几何、文字、ID）**
先 `python -B "$K/stylecheck.py" extract <参考图目录> work/style_draft.json` 抽候选白名单，逐一确认语义后写成 style.json；再写 map.json：
`{"colors":{"#FF0000":"#1F2937"},"font_family":"Arial","font_size":{"12":"14"},"font_weight":{"normal":"600"},"stroke_width":{"1.5":"3"},"stroke_linecap":"round","stroke_linejoin":"round","allow_unmapped":false}`。stylecheck 同时统计 font-style、text-anchor、opacity、fill-opacity、stroke-opacity。
运行 `python -B "$K/restyle.py" <原SVG目录> <输出目录> map.json --style style.json`。脚本改写 XML 属性、内联 style 与 `<style>` CSS 中的颜色/字体/字号/字重/线宽/端点；几何、ID、文本、链接和其他属性原样保留。未映射且不在白名单的颜色/字体直接报错而不是静默改语义（仅在人工确认安全后才用 `--allow-unmapped`）。输出 `restyle_report.json`、SVG、逐图 PNG；带 `--style` 时白名单不通过即非零退出。也可用 `--map 旧=新 --font Arial` 复现等价映射。

**路线 B：在现有图稿上原位新增或替换对象（SVG 或 PNG 底图，不要求单链）**
写 spec.json 后运行 `python -B "$K/compose.py" spec.json <输出目录>`，可用 `--verify <输出目录>` 独立复核；`--svg-only` 只写矢量，不声称已有预览。spec 支持单图或 `{"case_id":...,"style":{...},"figures":[...]}` 多图；每图字段 `base`（原 SVG 或 PNG）、`output`（图名）、`style`、`ops`、可选 `prior`（上一版 build/compose 输出目录，检查 style 与资产不漂移）。style 至少含 `font/size/weight/ink/paper`。每个 op：
`{"id":"new1","asset":"lens","role":"lens","file":"assets/lens.png","center":[240,120] 或 "x"/"y" 或 "bbox":[x,y,w,h],"w":80,"h":80,"label":"Lens","label_xy":[240,180],"label_size":14,"source":"...","replace_id":"old-id","replace_attr":{"attr":"data-role","value":"old"},"keep_ids":["old-label"],"allow_text_remove":0,"after_ref":"some-id" 或 "before_ref":"...","erase_bbox":[x,y,w,h],"fill":"#FFFFFF"}`。
替换时只删明确指定的 `replace_id`/`replace_attr` 子树，`keep_ids` 内元素保留；新文本默认不允许删除原文本（`allow_text_remove:true` 或数字授权后才可）。原图全部可见文本（含 `<tspan>` 等嵌套文本，按完整文本多重集合，除授权移除）与原 ID（除替换项）必须精确保持，viewBox/画布不变。每图可写 `expect` 落盘数量期望：`{"counts":{"lens":1}}`（精确）、`"min":{...}`、`"max":{...}`、`"required":["lens"]` 或扁平 `{"lens":1}`；顶层还可写 `expect:{"figures":N,"total_ops":N,"asset_counts":{...},"required_assets":[...],"min":{...},"max":{...}}`。缺数量、超量、少必需素材都会令 compose 非零退出。PNG 底图默认开启 `pixel_check`：插入 bbox、标签允许框、`erase_bbox` 之外的像素有任何变化即失败；不能删底图上的矢量对象（需用 SVG 底图，或先用 `erase_bbox` 覆盖旧区域再插入新素材并记录依据）。`erase_bbox` 用于遮掉底图中被替换的旧对象（可给 `fill`，默认 style.paper/白色），会写入 patch 记录。复杂 SVG 资产（含 defs/渐变/filter/CSS）会按需栅格化后嵌入，`asset_mode=rasterized_from_svg` 如实记录，原资产与栅格副本都进 masters；可编辑优先用简单 SVG/PNG。输出 `compose_registry.json`、`mapping.csv`、`style.json`、SVG、PNG 与 masters/。

**路线 C：从零组版或重构系列（链式或自由拓扑）**
用 series.py。等距单链时 plan.json 每图给 `direction`、`nodes`、`edges`；分支/汇合/网格/多对象节点用每图 `"layout":"free"`，节点用 `xy:[cx,cy]` 指定中心（无 xy 时按画布自动分栏），`edges` 可为任意无自环/无重复的边，节点可多对象但每个放置仍需稳定 `id/role/asset/label/evidence`。运行 `python -B "$K/series.py" plan.json build`，再 `python -B "$K/series.py" build` 验证；build 产出 SVG、逐图 PNG、masters/、registry.json，以及可复用的 style.json 和 mapping.csv。plan 顶层 `"series"` 契约（order/figures/direction/total_nodes/asset_counts/asset_required/asset_min 任选）用 `--audit` 核对并产出 audit.json；`asset_counts` 是整册精确总量（含 0 的素材也可声明），`asset_required` 要求至少出现，`asset_min` 要求至少 N 个。默认调用 Inkscape、rsvg-convert、CairoSVG 或 resvg_py；若渲染缺失用 `--svg-only` 另建目录并另法渲染，不能声称已有预览。
**增量更新**：先复制上次完整 build，保留旧图，新图用新 ID，仅在 `replace` 数组填获准替换的旧 ID 与理由；`python -B "$K/series.py" copy/next.json next --prior build` 默认拒绝既有母版/样式漂移，未触碰图逐字节不变。新增/替换单图也可直接在上一版 SVG 输出上用路线 B 的 compose（`base` 指向上版图稿、`prior` 指向上版目录），沿用同一 masters 和 style.json；明确授权全系列换版时另立版本和影响清单，不覆盖上次合格结果。

**路线 D：新增对象需生图时**，先用 brief.py 按计划生成请求并真实调用模型，把核准母版写回文件再进入 A/B/C；脚本不能替代模型调用。任何路线都保留来源、母版散列和样式版本，不跨案例复用。

**路线 E：只有平涂渲染 PNG、没有可编辑 SVG 时按色板统一**
若图稿是矢量渲染出的扁平色块 PNG（背景/线条/填色/文字抗锯齿，无照片、渐变、阴影），运行 `python -B "$K/pngrestyle.py" <原PNG目录> <输出目录> map.json --style style.json [--paper #FFFFFF]`。map.json 同路线 A 的 `colors`；脚本只替换精确源色及源色到纸色之间的抗锯齿边缘混合像素（保留 alpha、几何和其余像素），逐图输出 PNG 与 `pngrestyle_report.json`（含变像素数、剩余主色、sha256、未映射比例）。只有在至少一种映射色达到 `--min-flat`（默认 4）个精确像素后才启用该源色边缘重映射，避免把深色文字边缘误当不存在的源色；整批无任何像素匹配即非零退出并清理输出，单图未含该色则原样复制并写 warning。`--style` 给出时报告的 `targets_not_in_style` 列出不在白名单的目标色，非空即非零退出，必须修复映射/更新已确认白名单后再交付；不适用于照片、渐变和阴影。若图稿有 SVG 结构，优先走 A/B。

## 4 从成品反查输入，再交付

- 用 `inventory.py` 的盘点值与最初独立内容清单逐图对照：图稿数、对象身份与逐图次数、标签逐字文本、方向、图例、连线关系、保留区域。脚本只能证明产物与计划一致，无法发现计划抄错或母版画错。对固定像素区做同尺寸差分；SVG 用 `compose.py --verify <out>` 或 `series.py <build>` 复核文本/ID/母版散列；PNG 底图看 `compose_registry.json` 的 `pixel_check.changed_outside_boxes==0`。
- 每张最终 SVG 真实渲染为 PNG 并打开，检查空白、透明度、缺字、遮挡和裁切。把所有图按相同显示尺度并排，按角色截取同尺寸对照；在目标栏宽看文字可读性。错误科学标签从源回填；重渲染受影响图并重新验证。
- 运行 `python -B "$K/stylecheck.py" <输出目录> work/stylecheck.json work/style.json`：白名单由案例参考样式规则提取并确认；逐张统计 fill/stroke/stroke-width/font-family/font-size/font-weight/linecap/linejoin，解析 XML 属性、内联 style 与 `<style>` CSS，颜色统一为 #RRGGBB。偏离白名单即失败必须修复；无参考规则时省略白名单只输出单图独有值警告，不自动改图。`extract` 对位图会先合成白底再取覆盖≥0.5% 的非白主色，仅作候选。
- 按合同指定文件名和格式把最终图稿、预览、可复用母版、配置、映射和可复跑配置交至 /app/output。交付前运行 `python -B "$K/deliver.py" /input/case.json /app/output --work work`：它只读最终输出，按 SVG sha256 匹配 compose/series/restyle 注册表（不匹配的旧 build 自动忽略；`style.json` 优先取匹配注册表目录、`--work`、case 输入目录或 case 内的 style/style_rules），生成 `series_manifest.json`（图稿、画布、完整文本、对象、sha256、来源、检查）、`asset_mapping.json` + `asset_mapping.csv`（含零次素材、母版、放置与替换 ID）、`style_config.json`（统一 style + 观测 token）、按等显示单元排布真实预览的 `series_contact_sheet.png`，并按 output_contract 补全 `result.json`（保留已有非空字段，未知必填项绝不编造）。若 `deliver_report.json` 的 `unresolved_required` 非空或 `--status complete` 下合同不通过，命令非零退出：按报告手工补真实字段/文件后重跑，不得用假值糊弄；实在未完成才用 `--status partial` 留诚实部分结果。随后可用 `python -B "$K/contract.py" /input/case.json /app/output/result.json --output-dir /app/output --report work/contract_report.json [--strict]` 独立复验；若不确定合同结构，可先 `--scaffold work/result_draft.json` 查看字段骨架，但它明确是未完成草稿，不能当最终结果。合同门禁检查 case_id 原样、output_contract 的所有字段与类型（兼容 JSON-Schema、字段名列表、required 字典/列表等）、拒绝 NaN/Infinity、递归检查像交付路径的字符串确实存在（`source/provenance/label/description` 等来源说明字段不作为交付路径）；`--strict` 还会把占位空值、空列表、空对象判为错误；任何 error 修完再交付。映射至少可从图号、阶段 ID 查到角色、素材 ID、来源、母版、样式版本和使用次数。记录真实性、局限和变化；禁止额外字段时另存允许的说明。只计已打开验过的实际产物，不把请求文件、示例或空模板当成结果。
- 参考预算 900 秒、64 次模型请求。先保存首张已验证图与配置再扩展；保留最后约 20% 做检查与交付。出错优先保护科学内容并提交诚实部分结果。

## 交付契约与验收速查（正式案例要点）

开工前从 /input/case.json 与 task.md 按实际键名锁定并在工作记录回显：图稿数量、待增补或替换的图稿、指定对象与数量、素材对应关系、参考样式规则、交付文件名与格式、result.json 的 output_contract 全字段；每案例素材与样式完全隔离，不跨案例复用。

1. **交付三件套**：风格统一后的图稿（可编辑 SVG + 真实渲染 PNG 预览，按合同命名）；可复用的素材对应关系和样式配置（registry.json 或 compose_registry.json 的 mapping/profile/masters、style.json、mapping.csv 与可复跑 plan/spec）；result.json（case_id 原样 + output_contract 全部字段与类型，逐项核对实际路径，只计已打开验收的产物）。
2. **科学内容保留验收**：逐图核对节点数、阅读方向、标签逐字文本、图例、连线端点与关系、保留区域与原稿一致；指定素材按 asset-mapping 准确落地、次数符合（含零次）；任何非授权差异回退。SVG 基图用文本多重集合+ID 保持校验，PNG 基图用像素保护区校验，不靠“看起来差不多”。
3. **风格统一验收**：语义色 HEX、描边、字体、图例位置与样式配置精确一致（未给容差时同母版、语义色、文字样式完全相同，抗锯齿不算新色）；新增/替换图继续沿用已确认母版与规则（compose `prior`、series `--prior`、stylecheck 白名单）。
4. 无可用生图工具、模型失败或渲染器缺失时保留错误与已完成部分，在 result.json 如实写明模型环节未完成，不得以脚本绘图充当生图调用，不得把请求文件、示例或空模板当成结果。
5. **系列契约审计**：plan.json 可声明顶层 "series" 契约 {"order": [图ID…], "figures": N, "direction": "LR|TB|RL|BT", "total_nodes": N, "asset_counts": {素材: N}, "asset_required": [素材…], "asset_min": {素材: N}}（均可选）；交付前运行 `python -B "$K/series.py" plan.json build --audit`，逐项核对 registry 与 plan 的图稿对应、每图 count=节点数、方向、总量及整册素材用量，任何漂移即失败并指出图 ID/素材；通过后生成 audit.json 作为系列一致性凭证。带 --prior 的增量版本同样可审。
6. **统一交付**：所有路线完成后运行 `deliver.py` 汇总 manifest/mapping/style/contact sheet 并回填 result.json；它不修改图稿，最终以 deliver_report.json 的 checks、unresolved_required 和 contract.passed 为准，再跑 `contract.py --strict` 独立复验。

## 使用增益与对照证据

`references/benchmark.md` + `scripts/bench.py`（0 次模型调用；模型环节在运行时按第 2 节执行）：基线为手拼 SVG 蒙太奇（无 registry/映射/校验），本 Skill 走 series.py/restyle.py/compose.py/contract.py/pngrestyle.py/deliver.py 的构建、验证与延续工作流。完整机器结果见 `assets/bench_report.json`。

| 样本 / 检查族 | 基线 | 本 Skill |
|---|---|---|
| 旧基准：初始 plan（2 图 5 节点，LR+TB，resvg 预览） | 2/9 | **11/11** |
| 旧基准：prior 工作流（替换 fig2、新增 fig3、负向探针守卫） | 2/10 | **11/11** |
| v6 扩展：restyle/compose/contract/free/sidecar/inventory | 不适用 | **14/14** |
| v7 扩展：tspan 文本、expect 数量、PNG 换色、deliver、audit 素材、hints、合同/清单边界 | 不适用 | **12/12** |

链式/自由布局校验、母版 sha256 锁定、registry 映射、可编辑标签、同尺寸 PNG 预览、SERIES VERIFIED、stylecheck 白名单（含 CSS/inline style）、restyle 未映射拦截、compose 文本/ID/像素保护与 prior 守卫、contract 字段/路径门禁、可复用 style.json/mapping.csv sidecar、完整嵌套文本保持、素材数量契约、PNG 抗锯齿边缘换色、统一交付 manifest/result 回填、inventory hints 为本 Skill 独有。合成母版与测试不冒充平台正式素材。复跑：`python3 scripts/bench.py --out <dir>`。