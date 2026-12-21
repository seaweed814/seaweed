# 学术汇报整册模板迁移

## 好任务
同一研究从组会转向答辩时，原稿对象和讲稿要迁进指定母版。改背景容易漏掉末页、错套同名版式或丢掉图号。验收单位是每个原对象、每个目标槽和每张导出页。

## 好作品
按 SKILL.md 操作。Python 3.10+，python-pptx 1.0.2、lxml、Pillow、PyMuPDF（import pymupdf），渲染用 LibreOffice 或目标软件真实导出的 PDF。探测依赖后使用环境已有工具，不能安装时按入口扩展路径处理。无联网需求。下例在空工作目录执行，K 指向包目录。合成接口示例仅演示一个槽，实际以指定模板与材料为准。

```sh
K=/skills/weekly-skill
python - <<'PY'
from pathlib import Path
from pptx import Presentation
import json
Presentation().save('template.pptx')
Path('paper.txt').write_text('Protocol. Clocks shared a trigger.',encoding='utf8')
s=dict(layout=[0,1],seconds=20,claim='Clocks shared a trigger',
 sources=[dict(doc='d',page=1,locator='Protocol',quote='Clocks shared a trigger.',kind='method')],
 fields=[dict(slot='ph:0',text='Clocks shared a trigger',refs=[0])],
 explain='Point out the common timing origin.',boundary='Accuracy was not reported here.',
 transition='What comparison does this allow?')
plan=dict(case_id='interface',mode='create',base='template.pptx',docs={'d':'paper.txt'},
 audience='Lab',seconds=30,limit=1,exact=1,min_pt=16,slides=[s])
Path('plan.json').write_text(json.dumps(plan),encoding='utf8')
PY
python -B "$K/deck.py" inspect template.pptx slots.json
python -B "$K/deck.py" index paper.txt pages.json
python -B "$K/adapt.py" apply plan.json v1
python -B "$K/adapt.py" check plan.json v1
python -B "$K/preview.py" plan.json v1 proof
```

示例输出为 v1/talk.pptx、evidence.json、inheritance.json 和 proof/talk.pdf、slide-1.png、render.json。已有真实导出时将 PDF 路径追加到最后一条命令，此时 PDF 保留原位置。每次使用新目录。工具抛错的目录为中间件，修复 plan 或环境后重跑。

- 跨模板时先执行 python -B "$K/adapt.py" scan old.pptx old.json。plan 增加 start 为 old.pptx、start_hash 为扫描的 sha256，routes 覆盖 objects 所有键。例如 {"1/2":{"to":[[1,"ph:0"]],"why":"保留方法主张"},"1/notes":{"to":[[1,"notes"]],"why":"重排过渡"}}。删项需空 to、why、omit_allowed_by 写明授权位置。组合对象另列内部映射。路径相对 plan。仅生成时可省略 start 相关字段。
- create 默认使用零页真实模板；edit 需要与计划等页的原稿，各字段填 before，每页填 before_notes。仅支持简单单段占位符，禁止改受保护字段。省略 pt 继承字号，指定时遵守 min_pt。母版、版式、refs 和 ref 从零起，ph 取实际 idx，页码从一起。docs 支持 PDF、UTF-8 txt/md（换页符分隔）。数字填 locks 如 ["8 ms"]，结果字段加 result 为 true。kind 枚举见 deck.py 的 preflight。
- 可选页字段 picture 示例 {"slot":"ph:1","ref":0,"rect":[20,80,420,260],"caption":"Fig. A 设备示意"}，裁框为无旋转 PDF 左上起算 pt，caption 必须是另一字段全文并含原定位。版式须有图片槽。辅助程序按 200 dpi 提取，需矢量、复杂表格或多图时走扩展路径。
- 每页判据写入复核表，列为预期、来源、容许范围、不确定性、实际、处置。主线与讲解允许等义缩写，要求限定条件和方向不变；页结构允许合并支撑但不可丢主张；图号、量纲与对应数据零容差；模板按真实关系与槽框核对；导出页宽高偏差超 1 pt、文本超框检索余量 3 pt、字号低于目标超过 0.5 pt 均提示复核。字体替代与图像是否正确须看图，渲染检查无法证明科学解释正确。


## 批量迁移参数与独立复查

以下均为可选 plan 顶层字段，按实际需求填写。所有操作仅写新目录。
- samples 示例 {"sha256":"以实际模板哈希替换","pages":[1,2],"authority":"任务书允许移除两张示范页的位置"}。仅限整份模板所有页面确认为样页，连续列出全部页号。分节、自定义放映、含必留内容或专属页面装饰时改用副本原位处理。不要把起始稿当示范页。
- footer 示例 {"FOOTER":"Lab","SLIDE_NUMBER":"{n}"}，skip_footer 示例 [1]。仅用于需要显式页脚的 create，在目标版式真实页脚槽填可编辑静态文本，n 是物理页序。改序后重跑。需动态域、不同起始页码或模板已有固定页脚时保留原生设置，不重复加。确认模板实际显示。
- style 示例 {"0/1/ph:0":{"fonts":["Arial-BoldMT"],"colors":["102040"],"pt":28}}。键为母版/版式/槽位，PDF 字体取去掉子集前缀的名称，颜色为六位大写 RGB。实际取值来自目标模板与指定环境。相同槽的组合变化会提示检查。图片区域按 PDF 边界 2 pt 内匹配，在 96×96 RGB 缩略图比较平均绝对差与相对于源图标准差的均方根误差，超过 10 灰阶或 0.45 触发复核。此为经验警报，稀疏线稿、字体替换和 PDF 分块需查看原尺寸，不能保证局部细节无误。
- 独立复核用 python -B "$K/review.py" gold.json v1/talk.pptx audit proof/talk.pdf。无真实 PDF 时省略最后参数，标明导出未验。audit 下保存 review.json 和 speaker.md。为上方单页示例另存如下 gold.json，真实任务按页展开，required 填全部必备角色，keep 写必须原样出现的引文片段，panel 可选，forbid 填禁止残留的旧稿文字，cue 为备注独有提示。
~~~json
{"template":"template.pptx","docs":{"d":"paper.txt"},"seconds":30,"required":["method"],"pages":[{"roles":["method"],"layout":[0,1],"seconds":20,"claim":"Clocks shared a trigger","cue":"common timing origin","acceptable":"同义描述共同触发","uncertainty":"未报告精度","evidence":[{"doc":"d","page":1,"locator":"Protocol","quote":"Clocks shared a trigger.","keep":["shared a trigger"]}]}]}
~~~
沿用自编的论文证据复查和模板写入模块，本版新增样页授权、页脚继承、主题与实际样式对照、图像区域复核。材料由使用者按授权提供。依赖按各自许可使用。无需联网。每轮保存输入和环境版本、相对路径、计划、实际命令、偏差记录、最终文件摘要。复跑比较物理页序、内容、版式链、槽位和同环境渲染，ZIP 时间戳差异不代表版式改变。

## 好效果

本地自制四页时钟实验材料已从普通稿迁入带示范页的宽屏模板，独立读回四页及讲稿。通过 Artifact Tool 查看四页预览及单独一页图示。检查拦截漏迁备注、末页字号漂移、结果改写、无效槽、未经授权的样页删除及 ms 误作 s。单独构造 PDF 图像区域检验时，初始平均误差漏报白色遮挡，加入相对误差后正常区域通过，错位与遮挡均报警。仅为局部功能检查。未运行正式对照、目标 Office 放映或本地 LibreOffice 正向 PDF 导出。增益以平台同条件结果为准，按实际记录比较首轮合格页数、返工页、耗时及遗漏项。


## 好效果（补充对照，2026-12-21）

scripts/bench.py 两条条件同一套 10 项机械检查（0 次模型调用）：基线
（python-pptx 只填标题）仅 4/19；本 Skill create 单页 10/10、create 双页
9/9、edit 跨稿继承 9/9（适用项合计 28/28），6 项负向探针全部拦截，含
LibreOffice 导出文本核对与源文优先复核表。数字与复跑命令见
references/benchmark.md，原始值 assets/bench_report.json。合成模板与平台
正式案例无关。
