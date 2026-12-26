# 最小调用示例（合成输入，示意输出，不是平台正式案例）

本目录只演示接口与完整流程；`minimal_paper.txt` 是自造短文，`result.example.json` 是示意输出，均不代表任何正式测试分数。所有文件为纯文本。

## 1 生成：从论文文本到 1 页可编辑演示稿

准备一个空模板（0 页）`template.pptx`，例如：

```python
from pptx import Presentation
Presentation().save("template.pptx")
```

把 `examples/minimal_paper.txt` 与 `examples/minimal_plan.json` 复制到工作目录，改成实际相对路径后运行（`K=/skills/weekly-skill`）：

```sh
python3 -B "$K/deck.py" index minimal_paper.txt pages.json
python3 -B "$K/deck.py" build minimal_plan.json out1
python3 -B "$K/deck.py" verify minimal_plan.json out1
python3 -B "$K/preview.py" minimal_plan.json out1 render1
cp "$K/examples/result.example.json" result.json
printf '%s\n' '{"case_id":"example-minimal-v5","output_contract":{"required":["case_id","deck","slides","speaker_notes","render_report","summary"]}}' > case.json
python3 -B "$K/deck.py" export minimal_plan.json out1 delivery result.json
python3 -B "$K/contract.py" case.json result.json --output-dir . --report contract_report.json
```

正式运行时把 `--output-dir` 换成平台约定的实际结果目录（通常是 `/app/output`），`result.json` 放在该目录；示例里的相对路径按当前工作目录校验。

示意输出（实际值取决于输入，`result.example.json` 只列结构）：

```json
{"case_id":"example-minimal-v5","deck":"out1/talk.pptx","slides":"delivery/slides.json",
 "speaker_notes":"delivery/notes.md","render_report":"render1/render.json",
 "summary":"1 页示例：The measured delay was 8 ms on the bench."}
```

`build` 成功时 stdout 类似 `DECK VERIFIED 1 pages 30 seconds`；`export` 写 `delivery/slides.json`（页级 claim/sources/visible/notes）与 `delivery/notes.md`；`preview.py` 写 `render1/talk.pdf`、`slide-1.png`、`render.json`。没有 LibreOffice 时，把真实导出的 PDF 作为第四个参数传给 `preview.py`。

## 2 改稿：起始稿最小 run 编辑

先扫描起始稿取得真实 `shape` 与 `run`（下面只是 scan 节选）：

```json
{"sha256":"<初始 pptx 的 sha256>","slide_count":1,"size":[9144000,6858000],
 "targets":[{"page":1,"area":"slide","shape":3,"name":"Content Placeholder 2",
   "runs":["The measured delay was ","8 ms"," on the bench."],
   "paras":[{"para":0,"text":"The measured delay was 8 ms on the bench.","editable":true}]}]}
```

- 若整段跨多个 run，使用 `"para":0,"before":"The measured delay was 8 ms on the bench.","after":"Delay on the bench was 8 ms."`（同一形状不要混用 `run`）。
- 若只改其中一个 run，使用 `"run":0` 或 `"run":1`，`before` 必须等于该 run 的完整旧文本；`locks:["8 ms"]`、`retain:["on the bench"]`。

然后：

```sh
python3 -B "$K/revise.py" scan initial.pptx scan.json
# 按 scan 结果写 request.json（骨架见 assets/request.template.json）
python3 -B "$K/revise.py" apply request.json initial.pptx r1
python3 -B "$K/revise.py" verify request.json r1
python3 -B "$K/preview.py" request.json r1 render1
python3 -B "$K/revise.py" restore r1 restored.pptx
```

示意输出：`r1/` 包含 `talk.pptx`、`diff.json`（逐页 changes 与包成员哈希）、`request.json`、`parent.pptx`；`restore` 生成的 `restored.pptx` 与 `initial.pptx` SHA-256 相同。这里没有正式案例结果或平台分数。
