# 好任务

一次学术改稿可能只要求把第三页改成适合评审的简短表述，却误删实验条件、改坏后页或沿用旧备注。这里选择有论文依据的局部改稿与回退。输入为已有演示、研究材料、修改指令、受众、页数与时限；输出为可编辑修订稿、页级证据、逐项差异与真实预览。可从模板建立初稿再迭代。不推测缺失数据，不代做文献综述。

# 好作品

SKILL.md 是入口。沿用并随包提供此前自编的 deck.py 模板填充与证据核验，扩展 preview.py 支持起始稿和改稿；本题新增 revise.py，直接限定可修改的 XML 文字节点，检查全包未批准内容，保留回退副本，逐页比较真实渲染像素。脚本均在同一目录，无外部私有资源。Python 3.10+，允许安装时用 python -m pip install python-pptx==1.0.2 "lxml>=4.9" "PyMuPDF>=1.24" "Pillow>=10"。另需实际字体和 LibreOffice 或指定渲染器。不要安装未授权服务。

## 最小调用示例

以下为自造单页接口练习。保存为 try_demo.py 并在空的工作目录执行 python try_demo.py；把脚本目录作为 PYTHONPATH 或把示例与三个脚本放在一起。实际任务必须读真实起始稿和论文。

```python
from pathlib import Path
from pptx import Presentation
from revise import targets, save, apply, verify, restore
from deck import hashfile

base = Path("initial.pptx")
assert not base.exists() and not Path("source.txt").exists()
d = Presentation()
slide = d.slides.add_slide(d.slide_layouts[1])
slide.shapes.title.text = "Bench test"
slide.placeholders[1].text = "The measured delay was 8 ms on the bench."
slide.notes_slide.notes_text_frame.text = "Point to the reference clock."
d.save(base)
Path("source.txt").write_text("Table A. The measured delay was 8 ms on the bench.", encoding="utf8")
idx = targets(base)
field = next(t for t in idx["targets"] if t["runs"][0].startswith("The measured"))
request = Path("request.json")
save(request, {
 "case_id":"demo", "round":"r1", "base_sha256":idx["sha256"],
 "docs":{"paper":"source.txt"}, "audience":"reviewers","limit":1,"seconds":45,
 "pages":[{"page":1,"role":"result","claim":"Bench test","seconds":35,
   "boundary":"Only the bench was tested.",
   "sources":[{"doc":"paper","page":1,"locator":"Table A","kind":"measured",
      "quote":"The measured delay was 8 ms on the bench."}]}],
 "changes":[{"page":1,"area":"slide","shape":field["shape"],"run":0,
   "before":field["runs"][0],"after":"Delay on the bench was 8 ms.",
   "why":"Shorten for reviewers","retain":["on the bench"],"refs":[0],
   "locks":["8 ms"],"result":True}]
})
apply(request,base,Path("r1"))
verify(request,Path("r1"))
restore(Path("r1"),Path("recovered.pptx"))
assert hashfile(base)==hashfile(Path("recovered.pptx"))
```

示例输出 r1/talk.pptx、diff.json、request.json 和 parent.pptx。diff 的 pages 每页包含证据、变更前后、改动原因与对象框；空 changes 表示该页不改，不能省略。parent 是工作区快照，不要把历史稿误交为最终稿。

## 真实调用与复核

```sh
K=/skills/weekly-skill
cd /app/work
python -B "$K/revise.py" scan initial.pptx inventory.json
python -B "$K/revise.py" apply request.json initial.pptx r1
python -B "$K/revise.py" verify request.json r1
python -B "$K/preview.py" original initial.pptx before
python -B "$K/preview.py" request.json r1 after
python -B "$K/revise.py" pixels r1 before after visible.json
python -B "$K/revise.py" restore r1 recovered.pptx
```

每轮单独保存请求与版本目录。相对材料路径以原请求所在目录为基准，复跑保留这个关系。area 为 slide 或 notes，page 及物理源页从 1 开始。shape 为该区域实际形状 ID，run 为该形状内按 XML 顺序的普通文字段零基序号，表格按单元格顺序展开。refs 是本页 sources 的零基序号。claim 必须是页面中可找到的短句。不支持组合内嵌、超链接文字及动态字段直接改写。要改数字另给 correction_reason 和准确来源，锁定整个数值及单位。retain 保留同一段的既有条件。锁定与短引只能做字符串验证，需要人工判断语义。sources.kind 取 measured、method、context、schematic、simulation、prior、limitation、interpretation、theory 或 metadata。PDF 定位和引文须在同页可搜索；文本以换页符分页。

图表及生成分支运行 deck.py inspect template.pptx slots.json、deck.py index paper.pdf pages.json、deck.py build plan.json v0、deck.py verify plan.json v0。用实际 Python 解释器执行。plan 复用示例的 case_id、docs、audience、limit、seconds，另填 mode 为 create、base 为无示例页的真实模板、min_pt 为字号下限、可选 exact 为固定页数。用 slides 代替 pages，各页保留 claim、sources、seconds、boundary，增加 explain、transition、layout 和 fields。layout 是零基母版与版式序号数组。fields 如 [{"slot":"ph:0","text":"Bench test","refs":[0]}]，ph 对应真实占位符 idx，id 对应 shape ID。每个标题或正文槽位单段，量与编号填 locks，实测结果标 result。原生表格填 cell 的一基行列。可选 picture 需含 slot 图片槽、ref 本页来源下标、rect 未旋转 PDF 左上角起算的四边坐标 pt、caption 图注。图注必须另作可编辑字段绑定同一来源，包含原定位。生成后有 evidence.json 和 talk.pptx。带样例稿可用 mode 为 edit，要求同页数，按原文填各字段 before 与每页 before_notes。复杂结构遵循入口的原生编辑路径。

preview.py 末尾可追加实际导出 PDF，跳过 LibreOffice 调用。检查页数、可提取文字、字体及 PNG。若使用其他真实渲染工具，按 slide-1.png 等连续命名再做 pixels，保持同环境同尺度。比较采用实际形状外框外扩约 2 像素以容纳像素取整，表格按全表，备注不划可修改区域。文本转曲、旋转、跨框阴影与动态日期可能触发人工复核。恢复操作生成新文件，不覆盖原件，不能替代外部签名或备份。

# 好效果

本地以合成四页时钟材料和带母版的默认模板生成初稿，第一轮改第三页正文和备注，第二轮只压缩第三页正文。两轮分别保持 53 和 54 个其他包成员的解压内容逐字节相同。用 Artifact Tool 渲染三版共 12 页，在 800×600 下两次第三页分别变化 5829 和 4319 个像素，编辑框外均为零，其他三页不变。第二轮恢复文件与第一轮 SHA-256 一致。

过期父版本、旧文不符、单位变化、限定语丢失、重复操作、错误定位、把前人结果标为实测、页面主张缺失和未锁数字均被拒绝。另测母版、非目标页和目标文字篡改均被检出。对未改页注入一个像素差异，报告为 1；误用原论文 PDF 作预览也触发检查。以上是本地功能试验。未测试平台正式输入及指定软件放映，未运行本机 LibreOffice 正向导出，没有基础 Agent 正式对照或节省时间的结论。


## 好效果（补充对照，2026-12-21）

scripts/bench.py 两条条件同一套 10 项机械检查（0 次模型调用）：基线
（python-pptx 整段替换）仅 4/19；本 Skill 单页、双页两样本 19/19（含
LibreOffice 导出文本核对与像素级 diff 范围核对），5 项负向探针全部拦截。
数字与复跑命令见 references/benchmark.md，原始值 assets/bench_report.json。
合成起始稿与平台正式案例无关。
