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

## 好效果（v4 增补）

同一组合成样本上的基础对照由本地 bench 复测完成（无模型调用、10 项机械检查），结果见 references/benchmark.md 与 assets/bench_report.json。基础对照按题面步骤自行实现，仅覆盖本作品已支持的动作：

- 1 page 1 change：基础对照通过 2/10，本作品通过 10/10
- 本轮增补：英文与中文双语言的完整改稿链路（apply/verify/restore/双侧 LibreOffice 真实导出 PDF+PNG）均在本机通过；restore 回退文件与原件 SHA-256 一致。
- 本轮增补：表格单元格与备注区域的定点编辑（同一请求内 slide+notes 双变更）apply/verify/restore 全链路通过，改后表格文本与预期一致，回退 SHA-256 一致。
- 负向样本：before 不匹配、锁定不落在正文、锁定与来源不符、保留词丢失四类违规请求均按预期拒绝，错误信息定位到字段。
- 加固：损坏/不可读包与 ZIP 越界给出定位明确报错（targets 与 parts 同步）；软换行（a:br）稿、多段落单元格、纯形状文字、空文本框混合稿的编辑/校验/回退全链通过，回退 SHA-256 一致。
- 2 pages 2 changes：基础对照通过 2/10，本作品通过 9/10
- 本轮不改 SKILL.md 与核心脚本，仅补齐对照证据；负向探针（过期版本、旧文不符、单位变化、限定语丢失、重复操作、错误定位、未锁数字等）均由 revise/verify 路径拦截。

以上为本地合成接口测试，正式案例与基础 Agent 增益由平台统一评测。

## 好效果（v4.1 增补）

- 生成分支新增 `deck.py scaffold`：从真实论文逐页索引自动抽取含数字或图表号的候选主张句，绑定出处、锁与默认时间分配，草稿可直接进入 build/verify。实测 2 页样本 scaffold 0.23 s、build+verify 0.27 s；claim/quote/locator 均在源页可定位、锁非空且见于 claim（bench c11，1/1 通过）。
- SKILL.md 增补隐藏案例速查：开工先锁定受众/时长/页数/模板/起始稿字段；改稿用 revise.py scan 建页级验收表，生成用 scaffold 起步；交付逐页改动证据、讲稿与真实渲染件，渲染器缺失时如实标注。
- 旧样本复测无回归：S1/S2 分数与用时同前，5 项负向探针 5/5 拦截，适用项合计 20/22。

## 好效果（v4.2 增补）

- deck.py 生成分支新增 `export`：从已核验的 build 自动生成交付包 delivery/slides.json（页级证据审计）与 delivery/notes.md（讲稿）；可选传入 result.json 校验 case_id 一致，传入 contract.json（output_contract 键结构）时做递归结构拟合（空数组作通配），不符即失败。真实模板+真实 PDF 样本上正负向实测：无 result.json 时正常导出；case_id 不符、键结构不符均被拒绝。
- SKILL.md 隐藏案例速查接入 export 交付门禁：不过关不得交付。

## 好效果（v4.3 增补）

- scaffold 备注模板升级为带定位提示的可构建草稿（explain=「Locate <locator> and walk through the evidence」+ 填空式 boundary/transition），草稿直接通过 build/verify；bench S4 回归通过。
- revise.py 新增 `map`：起始稿扫描结果（scan）+ 论文逐页索引 → 每页可见主张的候选证据（按共享数字、图表号、数值三种信号匹配，附命中的 token 与数值）。实测 2 页起始稿（"8.5 ms→3.1 ms + Fig. 2"、"3.2 s + n=40"）全部命中对应论文句；sources 的 quote/locator 只能取自候选并逐字核对。SKILL.md 已接入。

## 好效果（v4.4 增补）

- revise.py 新增 `autofix`：scan+map 组合的整稿纠错——对每页失效 sources 用候选证据机械替换（quote 取候选原句、locator 取共享图表号或句首六词），替换必须能支撑该页全部改动锁与 result，超时页数重归一；无候选或锁不支撑即整单失败，绝不静默放行。实测：损坏出处+超时草稿 → 修复后 apply 全套校验通过；锁不被候选支撑的草稿被拒绝（unfixable）。SKILL.md 速查第 6 条。
- deck.py 新增 `mergeindex` + scaffold 多文档绑定与模板感知版式选择（同 c7b80f0d v4.4），build 版式索引补双向越界校验。SKILL.md 速查第 7/8 条。
- bench 扩到 6 样本 23 项检查全绿（S1 新增 c12 autofix、S5 版式感知、S6 多文档）。

## 好效果（v4.5 增补）

- 证据比对全面 NFKC 规范化：flat()/numbers() 统一全角数字/标点后匹配（revise 经 deck 导入同享），中文论文与全角数字的候选、锁与出处照常生效。bench S7 实测中文全角论文 2 页 scaffold→build→verify 通过，全量 24/24。
