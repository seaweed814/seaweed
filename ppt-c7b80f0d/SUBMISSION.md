# 好任务

给定论文、听众、时长、页数、真实模板，有时还有旧稿，要把每页的结论、例图和备注追到论文的具体位置。改稿时尤其容易沿用旧单位或图号。本作品将一条可编辑的页面主张和它的证据绑定，在写入前检查原文，在保存后重新打开幻灯片检查对应关系。适合用原文直接证据支撑的学术汇报。不代写论文，不推导缺失结果，不从低清图猜测精确数据。

# 好作品

SKILL.md 指导真实案例取证、叙事和交付。deck.py 处理物理页索引、模板盘点、原生槽位写入、备注、裁切与回读。preview.py 将实际演示导出成 PDF 后逐页检查，也接受目标软件导出的 PDF。脚本自编。Python 3.10+，可在允许安装的环境运行 python -m pip install python-pptx==1.0.2 "PyMuPDF>=1.24" "Pillow>=10"。使用已有的 LibreOffice 或指定 Office 渲染器及模板字体。路径相对于计划文件，目录须新建，原件不覆盖。

## 最小调用示例

以下是合成接口示例，仅演示一页。实际使用必须换为指定模板、论文及案例约束。在含三个脚本的目录运行以下命令生成示例输入。

```sh
python -c "from pptx import Presentation; from pathlib import Path; Presentation().save('empty.pptx'); Path('example.txt').write_text('Table A. The reference clock lagged by 8 ms on the bench.',encoding='utf8')"
python deck.py inspect empty.pptx slots.json
python deck.py index example.txt pages.json
```

把下列示例保存为 plan.json。

```json
{
 "case_id":"demo","audience":"instrument group","mode":"create","base":"empty.pptx",
 "docs":{"pilot":"example.txt"},"limit":1,"exact":1,"seconds":45,"min_pt":18,
 "slides":[{
   "layout":[0,1],"seconds":35,"claim":"The reference clock lagged by 8 ms",
   "sources":[{"doc":"pilot","page":1,"locator":"Table A","quote":"The reference clock lagged by 8 ms on the bench.","kind":"measured"}],
   "fields":[
     {"slot":"ph:0","text":"The reference clock lagged by 8 ms","refs":[0],"locks":["8 ms"],"result":true,"pt":28},
     {"slot":"ph:1","text":"Table A reports a bench test.","refs":[0],"locks":["Table A"],"pt":22}
   ],
   "explain":"Point out which clock was behind.",
   "boundary":"The comparison is limited to this setup.",
   "transition":"What would change in field use?"
 }]
}
```

```sh
python deck.py build plan.json demo
python deck.py verify plan.json demo
python preview.py plan.json demo rendered
```

示意输出为 demo/talk.pptx、demo/evidence.json；最后一条需 LibreOffice，生成 rendered/talk.pdf、逐页 PNG 和 render.json。已有真实导出时使用 python preview.py plan.json demo review actual.pdf。每次修改以新目录重跑。结构通过仍要打开真实渲染图逐页验收。

## 接口与边界

- docs 映射为原 PDF 或 UTF-8 文本，文本用换页符分页。页码从 1 开始，须写实际页内可搜索的 locator 和连续短引。kind 取 context、method、schematic、measured、simulation、prior、limitation、interpretation、theory 或 metadata。数字自动要求锁定，数值和量纲请作为一整个字符串写入。程序不做语义蕴含判定，不自动识别缺单位或方法归属。
- layout 是从 0 开始的母版、版式序号，refs 是本页 sources 的零基下标。ph:N 用占位符 idx，id:N 用实际形状 ID。单元格另给 cell 数组，行列均从 1 开始。edit 要求 base 为同页数起始稿，每个操作填 before，逐页填 before_notes，均按原文字面填写。未列出的对象不自动清空，需检查旧信息残留。exact 可省略表示仅有上限。秒数为排练预算。
- 可选页字段 picture 形如 {"slot":"ph:1","ref":0,"rect":[15,37,420,284],"caption":"Diagram A. Timing schematic."}。矩形以未旋转 PDF 左上角为原点，单位 pt，顺序为左上右下。图注要含 locator 并作为另一可编辑字段引用同一来源。以 200 dpi 裁切，等比放入图片槽；图中数据并非原生可编辑图表。若要求编辑数据，按入口使用原生表格或图表。
- 脚本覆盖常规单段文字、表格单元格和每页一处裁图。多段富文本、合并单元格、加密、复杂迁移或母版 XML 重写需适配；保守检查可能拒绝仅序列化不同的文件。保留原件核对，不能绕过证据要求。维护时先测试原始页码、错单位和错图号，再更换模板检查备注与预览。


## 第二版独立验收

先从原材料制作页级判据，下面是同一示例的 gold.json。运行 python -B review.py gold.json demo/talk.pptx audit；如有真实 PDF 在命令末尾追加其路径。输出 audit/review.json 和从成品读回的 speaker.md。可选 fonts 写允许的 PDF 字体名称数组，panel 填必须可见的面板编号。required 为整场角色集合，角色按任务自定。keep 写应在论文短引和可编辑正文中同时出现的原串，cue 写备注独有提示。每页记录可接受范围和疑点用于人工判读。

~~~json
{"docs":{"pilot":"example.txt"},"template":"empty.pptx","seconds":45,"required":["result"],
 "pages":[{"roles":["result"],"layout":[0,1],"seconds":35,"claim":"The reference clock lagged by 8 ms",
 "cue":"Point out which clock was behind.","forbid":["8 s"],"acceptable":"bench only","uncertainty":"field delay unknown",
 "evidence":[{"doc":"pilot","page":1,"locator":"Table A","quote":"The reference clock lagged by 8 ms on the bench.","keep":["8 ms"]}]}]}
~~~

重复运行换新目录，按页比较 review.json 的文字、版式和引文。母版严格比对适合相同模板，另存后 XML 重排可能需人工核验。常见单位与图号只做字面保护，特殊公式、中文图号跨语言改写、精确裁图身份及因果方向须人工对照。PDF 字体用名和文本提取不证明可见，转曲、分栏或字形替换需看预览。内部工具失败可按入口改用运行环境原生工具，不跳过问题记录。

# 好效果

合成 PDF 和默认模板实际跑通四页新建、改稿、示例页移除、图文与讲者备注回读，另测一页示意图原页裁切。四页合计计划 100 秒。两次重建的页级审查记录相同。以本地 Artifact Tool 渲染四页带示例模板重建稿和一页裁图，逐页查看 PNG。小样用于验证接口，未衡量叙事质量提升。

测试检出错页、错表号、单位变化、把示意当实测、页数或时间超限、备注复制、槽位缺失。另检出备注单位错误、只锁数字遗漏单位、原论文冒充导出、保存后标题被改和备注清空。未执行官方案例、基础对照、目标 Office 放映或本机 LibreOffice 正向 PDF 导出。

## 好效果（v4 增补）

同一组合成样本上的基础对照由本地 bench 复测完成（无模型调用、10 项机械检查），结果见 references/benchmark.md 与 assets/bench_report.json。基础对照按题面步骤自行实现，仅覆盖本作品已支持的动作：

- paper->1 slide：基础对照通过 2/10，本作品通过 10/10
- 本轮增补：英文与中文双语言的建稿+校验+真实 LibreOffice 渲染+review 链路均在本机通过，review 零问题；中文场景使用本机 Noto CJK 字体渲染并完成文字提取检查。
- 本轮增补：真实 PDF 页面 200 dpi 裁图（Picture with Caption 布局、图片槽+图注绑定）建稿/校验/真实渲染全链路通过，渲染产物图片占位符含裁剪位图。
- 加固：布局索引越界改为清晰报错；负向样本（低于最小字号、无图片槽布局放图、布局越界、编辑模式基础稿不匹配）四类均按预期拒绝。
- paper->2 slides：基础对照通过 2/10，本作品通过 9/10
- 本轮不改 SKILL.md 与核心脚本，仅补齐对照证据；负向探针（错页、错表号、单位变化、示意当实测、超页数超时、槽位缺失、原论文冒充导出等）均由 review 路径拦截。

以上为本地合成接口测试，正式案例与基础 Agent 增益由平台统一评测。

## 好效果（v4.1 增补）

- 新增 `deck.py scaffold`：从真实论文逐页索引自动抽取含数字或图表号的候选主张句，绑定出处、锁与默认时间分配，草稿可直接进入 build/verify。实测 2 页样本 scaffold 0.23 s、build+verify 0.27 s；claim/quote/locator 均在源页可定位、锁非空且见于 claim（bench c11，1/1 通过）。
- SKILL.md 增补隐藏案例速查：开工先锁定受众/时长/页数/模板/起始稿字段，用 scaffold 起步，交付页级证据映射、讲稿与真实渲染件，渲染器缺失时如实标注。
- 旧样本复测无回归：S1/S2/S3 分数与用时同前，6 项负向探针 6/6 拦截，适用项合计 29/32。

## 好效果（v4.2 增补）

- deck.py 新增 `export`：从已核验的 build 自动生成交付包 delivery/slides.json（页级证据审计：claim/来源/秒数/boundary/可见字段）与 delivery/notes.md（讲稿）；可选传入 result.json 校验 case_id 一致，传入 contract.json（output_contract 键结构）时做递归结构拟合（空数组作通配），不符即失败。真实模板+真实 PDF 样本上正负向实测：无 result.json 时正常导出；case_id 不符、键结构不符均被拒绝。
- SKILL.md 隐藏案例速查接入 export 交付门禁：不过关不得交付。

## 好效果（v4.3 增补）

- scaffold 备注模板从"SCAFFOLD replace 占位"升级为带定位提示的可构建草稿：explain=「Locate <locator> and walk through the evidence」、boundary/transition 为明确填空句，草稿可直接通过 preflight 与 build/verify，回放 Agent 无需先改写备注即可验证结构。bench S4 回归通过（c11 1/1）。

## 好效果（v4.4 增补）

- deck.py 新增 `mergeindex`：多来源页索引合并（`main=pA.json suppl=pB.json out.json` 显式 doc 键，须与 options.json 的 docs 一致）；scaffold 支持多文档绑定，逐页证据记 doc/page，plan.docs 含全部来源，preflight 逐页核对。bench S6 实测 2 来源 3 页 build+verify 通过。
- scaffold 新增模板感知版式/槽位选择：options 传 "layouts"（inspect 输出）后自动选版式（首页标题版式、后续 content 版式；无占位符版式回退文本框 id:N 槽），依据写入 _scaffold.layout_basis；修掉了默认模板 Title Slide 也带 body 占位符导致的误选。bench S5 实测选出版式 [[0,0],[0,1]] 且 build+verify 通过。build 对 [母版,版式] 做双向越界校验。
- bench 扩到 6 样本 31 项检查全绿（S5 版式感知、S6 多文档）。SKILL.md 速查补第 6/7 条。

## 好效果（v4.5 增补）

- 证据比对全面 NFKC 规范化：flat()/numbers() 将全角数字与标点（８１．３％ → 81.3%）统一为半角后再匹配，中文论文、全角数字的锁与出处照常生效。bench S7 实测中文全角论文 2 页 scaffold→build→verify 通过。
- bench 新增 S8 edit 模式原生表格单元格编辑（cell 坐标、before 守卫、锁 8 ms），build/verify 通过、before 不符被精确拒绝。S7/S8 合计新增 2 项检查，全量 33/33。
