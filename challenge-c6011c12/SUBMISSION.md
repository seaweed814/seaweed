# 好任务

面向科研论文/汇报中的**已有 SVG 系列图**：不同图稿用不同工具导出（Inkscape、matplotlib、Origin 等），同一类对象（sample/device）画法、配色、字体、字号和描边不一致，案例还给出 `style.json`、素材 SVG 与 `assets_map.json`、`terms.csv`。目标是交付可编辑 SVG 图稿、真实 PNG 预览、可复用的样式配置与逐对象素材映射，以及符合 `output_contract` 的 `result.json`；同时保留原有科学标签、定量值、对象数、方向和几何。不负责重新创作科学内容、实验设计、论文写作，也不把未提供的对象为对称而增补；`terms.csv` 只登记不擅自翻译。

# 好作品

入口 `SKILL.md` 给出两条路线：**现有 SVG 系列**默认跑 `unify.py`，然后跑独立 `verify_series.py`；**需要新图/新对象/位图改绘**时按 `brief.py` → 真实生图工具 → `series.py`（单链或自由拓扑）或原位编辑流程。所有脚本均为自编 Python 3.10+ 文本，不持有账号、密钥或本机路径。

- `unify.py`：读取 `case.json`、`style.json`（兼容 `palette.colors`/`palette.primary`/`typography.levels`/扁平字体字段）、系列 SVG、`assets_map.json`（扁平/嵌套/列表，含 `required_counts` 与 `stage_to_asset`）及 `terms.csv`。自动识别 `class="node node-…"`/`data-node-id`/`data-object-type`/`data-asset-id` 与无属性对象组；将 `<style>`（`:root` 变量、`var()`、`rgba()`、`hsl()`、类选择器）内联并移除；按类型锁定调色板颜色，统一字体与字号层级、描边与盒圆角；把素材 SVG 以 `<symbol id="icon-…">` + `<use>` 注入对象，缺失属性时用标签/别名/`stage_to_asset` 回退；保留原文、对象数、画布、路径几何和 ID。写出 `figures/*.svg|png`、`style_spec.json`（含 `type_colors`、`icons`、`asset_icons`）、`asset_map.json`（逐对象行、`asset_sha256`、`how_to_reuse`）、`verification.json`、`summary/report` 与镜像合同字段的 `result.json`。
- `verify_series.py`：不导入 `unify.py`，独立重读源稿与成品，逐项检查图数、`case_id`、`output_contract` 字段、文字逐字、对象数与标签、`preserve` 定量值、画布、字体/字号、类型色/调色板、素材声明=可用=使用、`<symbol>/<use>`、PNG 预览；任何硬失败返回非零。
- `brief.py`：按角色去重生成实际生图请求（脚本只备料，不伪造模型调用）。
- `series.py`：从 plan.json 编译等距单链或 `"layout":"free"` 拓扑，锁定母版 sha256，输出 registry/mapping/PNG，支持 `--audit` 系列契约与 `--prior` 增量守卫。
- `stylecheck.py`：从参考图抽取白名单并对成稿做 fill/stroke/字体等硬校验；`extract` 仅给候选，必须人工确认语义。

复用：新图只需保持 `style_spec.json` 的 `palette/type_colors/typography/icons` 与 `asset_icons` 键不变，并在对象组上保留 `data-object-type`、`data-asset-id`；`asset_map.json` 的 `how_to_reuse` 给出 step。脚本不依赖作者机器，渲染用 resvg_py/rsvg-convert/inkscape 中可用者。

# 好效果

只列实际做过的本地验证（0 次模型调用，合成文本夹具，不代表平台正式分数）：

1. `scripts/bench.py`（旧 `series.py` 工作流，Python 3.12.11 + resvg-py 0.5.0）：基线 4/22 → 本 Skill **22/22**；含未声明替换、风格漂移、方向漂移、节点总量漂移等负向探针被拒绝。
2. `scripts/bench_v8.py`（`unify.py` + `verify_series.py`）：5 个合成案例 **5/5** 通过，覆盖两图、三图+tspan、两图+3 素材+扁平 `assets_map`（含标签回退与 `<symbol>/<use>`）、`terms.csv` 不翻译、以及 CSS 变量/`rgba`/`hsl`/无属性组/嵌套 `assets_map`+`required_counts` 边界；3 个负向探针 **3/3** 被 `verify_series.py` 拦截（改文字、删配置、断图标引用）。报告见 `assets/bench_v8_report.json`。
3. 逐张打开实际渲染 PNG 与源稿对照（2 图无素材、2 图 3 素材、三图案例），确认标签、数值、对象数、类型色、图标方向与画布保持；`result.json` 的 `style_spec`/`asset_map`/`verification`/`summary` 均非空并与独立校验一致。

仍会失败或有限制：`unify.py` 只处理已有 SVG，不处理纯 PNG/JPG 系列、需要新画对象或缺失必选图的场景（走 `brief.py`+生图+`series.py`/人工）；复杂 CSS 选择器（伪类、媒体查询、属性选择器）只做有限内联；生图模型的形体遵循程度未在本地验证；`terms.csv` 不翻译；复杂自由拓扑的自动排版与科学结构细节仍需逐图人工复核。未运行平台正式案例，不声称任何正式分数或名次。