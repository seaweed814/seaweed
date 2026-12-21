# 好任务

多幅科研流程图中，同一装置在不同阶段反复出现。若每次让模型另画一遍，即使色彩近似，也可能多出一个零件、误接一条箭头，或者把原本纵向的过程改为横向。目标是让一个已核准的对象在图、阶段和后续版本之间有可追踪的身份。输入为已有图、说明、素材、风格参照和增补范围，输出为实际系列图、可复用母版与映射、样式配置和案例要求的元数据。不推断未知机理，不补造数据，也不把题外装饰当作改进。

# 好作品

入口 SKILL.md 指导运行时 Agent 按案例读材料、调用平台模型、确认母版、组版、复查并交付。brief.py 为每种待生成素材合并相同请求，避免按图数反复抽样；series.py 编译和验证适用的单链版式，复杂结构按入口的原位编辑流程处理。两脚本为自编 Python 3.10+ 文本，不持有账户信息。渲染优先使用环境已有工具，空环境示例依赖可从 PyPI 安装 python -m pip install resvg-py==0.5.0。字体须实际可用。按合同交付，不依赖作者电脑。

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
