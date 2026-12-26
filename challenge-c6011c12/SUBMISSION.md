# 好任务

多幅科研流程图中，同一装置在不同阶段反复出现。若每次让模型另画一遍，即使色彩近似，也可能多出一个零件、误接一条箭头，或者把原本纵向的过程改为横向。目标是让一个已核准的对象在图、阶段和后续版本之间有可追踪的身份。输入为已有图、说明、素材、风格参照和增补范围，输出为实际系列图、可复用母版与映射、样式配置和案例要求的元数据。不推断未知机理，不补造数据，也不把题外装饰当作改进。

# 好作品

入口 SKILL.md 指导运行时 Agent 按案例读材料、调用平台模型、确认母版、组版、复查并交付。brief.py 为每种待生成素材合并相同请求，避免按图数反复抽样；series.py 编译和验证适用的单链或自由拓扑版式；v6 新增 inventory/restyle/compose/contract/stylecheck 增强脚本处理已有 SVG/PNG 的风格归一、原位替换、合同门禁（详见文末 v6 扩展节）。两脚本为自编 Python 3.10+ 文本，不持有账户信息。渲染优先使用环境已有工具，空环境示例依赖可从 PyPI 安装 python -m pip install resvg-py==0.5.0。字体须实际可用。按合同交付，不依赖作者电脑。

下面只示意配置语法，需要换成实际输入。plan.json 同目录放置获准的对象文件。每个 role 是稳定语义，每个 asset 是稳定母版，每个节点是一次放置。不同状态不用同一 ID。字段 source 与 evidence 填实际来源位置；画布和长度均为 SVG 用户单位，默认等于输出像素。方向 LR、RL、TB、BT 分别表示向右、左、下、上，nodes 按科学顺序填写，不能按屏幕左到右强排。

```json
{
 "case_id":"interface-only",
 "profile":{
  "style":{"font":"Arial","weight":600,"size":20,"ink":"#112F45","paper":"#FFFFFF","arrow":"#155663","line":3,"gap":10,"icon":[100,100],"notes":"front view, fill #D1EBEB, outline #155663 width 4 per 100, no shadow"},
  "roles":{
   "tray":{"asset":"tray","file":"tray.svg","meaning":"input tray","source":"inventory item 1"},
   "lens":{"asset":"lens","file":"lens.png","meaning":"inspection lens","source":"inventory item 2","generate":true,"refs":[{"path":"original.png","use":"identity","scope":"lens outline"},{"path":"reference.png","use":"style","scope":"stroke and fill"}],"preserve":"one circular lens and one handle","allowed":"stroke and fill only"}
  }
 },
 "figures":[{"id":"PanelA","canvas":[500,200],"direction":"LR","count":2,"nodes":[
 {"id":"a","role":"tray","asset":"tray","label":"Input","evidence":"source stage 1"},
 {"id":"b","role":"lens","asset":"lens","label":"Inspect","evidence":"source stage 2"}],"edges":[["a","b"]]}]
}
```

1. 在 /app/work 执行 python -B /skills/weekly-skill/brief.py plan.json jobs。读取 jobs/lens.json，将提示与对应参考附件交给环境真实生图工具。请求文件不会自动发出。按入口检查返回图，获准后保存 lens.png，更新配置和来源，不要把原图误标为模型生成。
2. 执行 python -B /skills/weekly-skill/series.py plan.json build，再运行 python -B /skills/weekly-skill/series.py build。示意产物为 PanelA.svg、PanelA.png、masters/、plan.json、registry.json。映射中 center 为节点框中心，母版在框内等比居中于标签上方。style.notes 约束生图及人工检查，不自动改写原件。
3. 增补按 SKILL.md 第三节操作。输入资产支持 PNG 及含 viewBox、绝对坐标和简单几何的 SVG。带滤镜、字体、CSS 或引用的复杂图标需保留原结构另行处理，不静默删元素。单链工具不处理非均匀间距、单节点多对象、多行数学标注或专用箭头。渲染器和字体版本可能影响像素，须固定环境再比较。

# 好效果

本地使用自制托盘和放大镜几何图形，在 Python 3.12、resvg_py 0.5.0 下从两张图开始，替换一张的标签并增加两张反向图。实际打开四张预览核对左右、上下四个方向、标签与箭头。四图共八次放置，未变图 SVG 与 PNG 逐字节相同。重复角色引用同一素材只产生一个请求文件。另以自制纯色 PNG 验证嵌入和渲染路径。

复核时分别修改节点数、素材 ID、字体、边方向、未授权旧图、旧图集合、标签长度，七种计划错误均被拒绝。修改现有 SVG、PNG、母版各一处，三种文件变化均被检出。上述检验针对配置、文件和排版，不验证对科学含义的理解。未在本地运行平台生图模型或正式案例，没有对照成绩。近似字体、复杂拓扑、科学结构细节和模型遵循程度仍需在实际图上复核。



## 好效果（补充对照，2026-12-21）

scripts/bench.py 两条条件同一套 10 项机械检查（0 次模型调用，模型环节在
运行时执行）：基线（手拼 SVG 蒙太奇）仅过 2 项；本 Skill 初始构建 9/9、
prior 延续工作流 10/10（含未声明替换与风格漂移两个负向探针被正确拒绝），
resvg-py 0.5.0 渲染 PNG 预览并逐项 SERIES VERIFIED。数字与复跑命令见
references/benchmark.md，原始值 assets/bench_report.json。合成母版与平台
正式素材无关。

## 好效果（补充 2，2026-12-22）

SKILL.md 增补「交付契约与验收速查」：正式案例要点按组织方公开说明对齐——
先锁定图稿数量、待增补/替换图稿、指定对象与数量、素材对应关系、参考样式
规则与 output_contract；交付三件套（可编辑 SVG+PNG 图稿、可复用素材对应
关系与样式配置、符合合同的 result.json）；逐图核对节点数/方向/标签/图例/
连线与保留区域，语义色、描边、字体与样式配置精确一致；模型或渲染器缺失
时保留已完成部分并如实标注。本节不改变 series.py/brief.py 行为，不影响
bench 复跑结果。

## 好效果（补充 3，2026-12-22）

新增 stylecheck.py：对成稿系列逐张统计 fill/stroke/stroke-width/font-family
取值，按案例参考样式规则白名单硬校验，偏离即拒绝；无白名单时输出单图独有
值警告。在 bench 的 2 图样本上实测：无白名单警告 0 条；白名单（5 语义色 +
描边 + DejaVu Sans）通过；白名单去掉白色后精确报出两图均含 off-style
#FFFFFF 并被拒绝。新增文件不影响 series.py/brief.py 与 bench 复跑。

## 好效果（补充 4，2026-12-22）

stylecheck.py 新增 `extract`：从参考图目录自动抽取候选风格白名单——SVG 取
fill/stroke/stroke-width/font-family 属性值，PNG/JPG 位图取覆盖≥0.5% 的非
白色主色。在 bench 的 2 图样本上实测抽取 7 个 fill（5 语义色+白+抗锯齿过渡
色）、1 个 stroke、1 个 stroke-width、1 个 font-family；以该白名单做硬校验
通过，去掉一个语义色后两图均被精确报出 off-style 并拒绝。白名单标注为草稿，
人工确认语义映射后作为硬校验输入。SKILL.md 已接入。

## 好效果（补充 5，2026-12-23）

series.py 新增 series 契约审计：plan.json 声明顶层 "series" {"order"/
"figures"/"direction"/"total_nodes" 均可选}，交付前 `series.py plan.json
build --audit` 逐项核对 registry 与 plan 图稿一一对应、每图 count==节点数、
方向与总量一致，漂移即失败并指明图 ID，通过后产出 audit.json 凭证。bench
负向实测：方向漂移（声明 LR 而 fig2 为 TB）、节点总量漂移（声明 5 实际 6）
均被精确拒绝；正样本 11/11、prior 样本 11/11 全绿。SKILL.md 交付契约速查
第 5 条接入。

# 好作品（v6 扩展，2026-12-26）

在保持 v5 单链编译与 prior 延续能力的基础上，v6 把入口按输入形态拆成四条可复用路线，并全部用标准库脚本离线实现（0 次模型调用；生图仍由运行时 Agent 按 SKILL.md 第 2 节真实调用）：

1. `inventory.py`：只读盘点输入目录，落盘每个文件的大小/sha256、SVG viewBox/文本/ID/颜色 token、图片尺寸/模式、JSON 字段和 output_contract 字段名，供开工前核对真实材料，不修改输入。
2. `stylecheck.py` v6：解析 XML 属性、内联 `style="..."` 与 `<style>` CSS，颜色统一规范为 `#RRGGBB`（#abc、rgb()/rgba()、命名色），检查 fill/stroke/stroke-width/font-family/font-size/font-weight/linecap/linejoin；白名单失败时先写 `stylecheck.json` 再非零退出；`extract` 对透明 PNG 先合成白底，输出规范化 token。
3. `restyle.py`：对已有 SVG 系列按显式映射批量统一颜色/字体/字号/字重/线宽/端点，保留几何、ID、文本和其他属性；未映射且不在白名单的颜色/字体报错；逐图重渲染 PNG，写 `restyle_report.json`，`--style` 时联动 stylecheck 硬校验。
4. `compose.py`：不要求单链，从已有 SVG 或 PNG 底图出发做局部替换/新增；支持 `replace_id`/`replace_attr`、`keep_ids`、`after_ref`/`before_ref`、任意坐标/bbox、可编辑标签、`erase_bbox` 覆盖旧区域和 `prior` 版本一致性守卫；强制保持原文本多重集合、原 ID（除替换项）和画布不变；PNG 底图开启像素保护；复杂 SVG 资产可栅格化嵌入并如实记录 `asset_mode`；输出 `compose_registry.json`/`mapping.csv`/`style.json`/SVG/PNG，`--verify` 可独立复核。
5. `contract.py`：校验 `case_id` 原样保留、`output_contract` 的所有声明字段与类型（兼容 JSON-Schema properties/required、fields 列表/字典、required_fields 等）、递归检查路径对应文件存在、拒绝 NaN/Infinity；支持 `--report` 与明确标记为未完成草稿的 `--scaffold`。
6. `series.py` 增强：保留原单链与 `--prior` 守卫，新增 `layout:"free"` 自由拓扑（任意分支/汇合，拒绝自环、重复边、同中心）；build 额外写出可复用 `style.json` 与 `mapping.csv` sidecar，verify 校验 sidecar 与 registry 一致；audit 对无 direction 的自由图不再崩溃而是按声明漂移检查。

以上脚本仅使用 Python 3.10+ 标准库与运行时已有 Pillow/resvg_py；不写凭证、不访问网络、不自动改图。合成测试位于 `scripts/bench.py`，与平台正式案例无关。

# 好效果（v6，2026-12-26）

在本地 Python 3.12、Pillow、resvg_py 0.5.0 下重跑 `python3 scripts/bench.py --out <dir>`：旧基准 22/22（基线与本 Skill 同一套检查时基线 4/22）、v6 新增 14/14，全部通过；完整机器报告已更新为 `assets/bench_report.json`。

v6 新增检查覆盖并实测通过：restyle 统一后字体/颜色/线宽全部落到白名单且逐字文本不变；未映射颜色被拒；含 `<style>` CSS 的 SVG 能被 stylecheck 识别并拒绝 off-style；`extract` 规范化透明 PNG 主色；compose 编辑 SVG 后 `--verify` 通过、未授权删文本被拒；PNG 底图像素保护通过，透明 RGBA 底图与 `erase_bbox` 叠加复杂 SVG 资产（自动栅格化并记录）通过；complex SVG 资产回退为栅格后像素保护区外零变化；contract 正样本通过且篡改 case_id/缺字段/非法类型/路径不存在等负向被拒；`layout:free` 分支拓扑与 `style.json`/`mapping.csv` sidecar 校验通过；inventory 能正确报告 SVG/PNG/JSON 元信息；compose 复用 prior 时同风格通过、风格漂移被拒。

仍存在的边界（未声称解决）：本基准是合成接口/合同/边界测试，不含平台隐藏案例和生图模型质量，不能替代正式分数；PNG 底图无法像 SVG 那样删除内部矢量对象，只能用 `erase_bbox` 覆盖并保留来源记录；复杂 SVG 资产若被栅格化嵌入，输出中该对象不是纯矢量；近似字体、复杂科学结构细节与模型遵循程度仍需打开最终图逐项复核。未在本地运行平台生图模型，也未取得正式案例的评分结果。

# 好作品（v7 扩展，2026-12-26）

在保持 v5/v6 全部脚本和兼容性的前提下，v7 面向“成稿能被复核、被复用、被再次交付”补了四类确定性能力（仍为 0 次模型调用、不联网、不写凭证）：

1. **完整文本与数量约束**：新增 `svgtext.py`，把 `<text>` 的完整可见文本（含 `<tspan>`/`<textPath>` 嵌套）作为统一抽取口径，`compose.py`/`restyle.py`/`inventory.py` 全部改用它，旧版只比 `<text>.text` 的漏检被消除。`compose.py` 新增逐图 `expect`（counts/min/max/required/扁平精确映射）与顶层 `expect`（figures/total_ops/asset_counts/required_assets/min/max），输出前对素材数量硬校验，缺量/超量/少必需素材均非零退出；替换时仅保留最上层 `keep_ids` 后代。
2. **合同与清单边界**：`contract.py` 的 `norm()` 现在支持字段名列表、required 字典、JSON-Schema properties 等形态，并把占位空值/空列表/空对象设为 `--strict` 错误；递归路径检查不再把 `source/provenance/label/description` 等来源说明误判为交付路径。`inventory.py` 新增 `hints`：带 JSON 路径的样式/素材/图稿/数量/合同候选字段、HEX 色、字体提及（含“字体 DejaVu Sans”这类无冒号写法）。
3. **位图换色路线**：新增 `pngrestyle.py`，对扁平矢量渲染 PNG 做“精确源色 + 源色到纸色抗锯齿边缘”重着色，保留 alpha 与几何、逐图记录变像素/剩余主色/sha256。只有精确源色像素达到 `--min-flat` 才启用该源色边缘映射，防止深色文字抗锯齿被误当不存在的源色；整批无匹配时非零退出并清理输出，单图无该色原样复制并写 warning；`--style` 下目标色不在白名单非零退出并写入 `targets_not_in_style`。
4. **统一交付**：新增 `deliver.py`，只读最终输出，按 SVG sha256 匹配 compose/series/restyle 注册表（陈旧 build 自动忽略），生成 `series_manifest.json`、`asset_mapping.json`+`asset_mapping.csv`（零次素材也列出）、`style_config.json`（优先读取匹配注册表/work/输入目录或 case 的已确认 style，再列观测 token）、真实 PNG 预览的 `series_contact_sheet.png`，并按 `output_contract` 填充 `result.json`（保留已有非空字段；未知必填项写入 `deliver_report.json` 的 `unresolved_required`，`--status complete` 时非零退出）。没有注册表的 SVG 还能从 `data-asset`/`data-object`/`<use>` 明确声明中提取对象放置，不猜测无名图元。`series.py --audit` 新增整册 `asset_counts`/`asset_required`/`asset_min` 精确审计并写入 `audit.json`；`stylecheck.py` 增加 `font-style`/`text-anchor`/`opacity` 等属性。

# 好效果（v7，2026-12-26）

同一台云主机（Python 3.12、Pillow、numpy、resvg-py 0.5.0）重跑 `python3 scripts/bench.py --out <dir>`：旧基准 22/22（基线 4/22）、v6 扩展 14/14、v7 新增 12/12 全部通过；报告已覆盖 `assets/bench_report.json`。v7 十二项实测覆盖：`<tspan>` 文本与保护、契约字段名列表与 required 字典、新增 stylecheck 属性、compose expect 正负、PNG 抗锯齿边缘换色（红残影像素 0）、无匹配配色守卫、deliver 的 manifest/mapping/style/contact sheet/result 回填、未知必填不编造、仅 restyle 交付、series 整册素材审计、inventory hints、只复制成稿并用 `--work` 传入旧 build 的交付。

另做了一次不依赖 bench 的端到端真实风格案例（自备合成数据，3 张有风格漂移的 SVG 系列，含 `<tspan>`、`data-asset` 和 3 次 lens 放置）：`inventory.py` 盘点 → `stylecheck.py extract` 候选 → `restyle.py --style` 归一（3 图 21 处 token 变更，0 off-style）→ `stylecheck.py` 白名单通过（0 off-style）→ 复制母版到 `out/masters/` → `deliver.py` 输出 3 图、3 次 lens 放置、`style_source=输入目录 style.json`、`style_consistent=true`、contract `--strict` 0 warning；`contract.py --strict` 最终 29 个字段全部通过。端到端暴露并修掉了两处问题：deliver 原先不读取输入目录/case 的样式配置、SVG 对象提取只认注册表。

边界仍如实说明：本基准与端到端样本都是自备合成材料，不含平台隐藏案例和生图模型质量，不代表正式成绩；`pngrestyle.py` 依赖 numpy+Pillow，只适合扁平矢量渲染 PNG，不处理照片/渐变/阴影；`deliver.py` 对没有 `data-asset`/`<use>` 或注册表的普通 SVG 不会擅自猜对象；未知合同字段不会被编造。

