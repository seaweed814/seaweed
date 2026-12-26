# 最小示例（文本字段参考）

本目录只放文本 JSON，不放 `.pptx/.pdf/.png`（题目规定提交包仅收文本）。`minimal_plan.json` 与 `minimal_gold.json` 对应一个自造的 1 页最小场景，展示字段如何填写；`minimal_result.json` 展示常规 `result.json` 的最小平铺字段。

## 准备临时输入

在提交包之外的临时目录（如 `/tmp/minimal_demo`）放入：

1. `template.pptx`：一个真实 `.pptx`，至少有标题正文版式和 `ph:0` 标题占位符；`layout:[0,5]` 需按你自己的 `inspect.json` 改成实际母版/版式索引。
2. `paper.txt`：UTF-8 文本，用换页符 `\f` 或分页后的 `pages.json` 对应页；第 1 页正文包含 `Results` 与连续句子 `The delay was 8 ms on the bench. Two groups were tested. The bench was warm.`。
3. `case.json`：最小示例可写 `{"case_id":"minimal-demo","output_contract":["case_id","deck","pdf","slides","notes","preview","font_report","status","summary","limitations"]}`；正式任务直接使用 `/input/case.json`。

## 复跑步骤

```sh
K=<本 Skill 目录>; W=/tmp/minimal_demo
cp "$K/examples/minimal_plan.json" "$W/plan.json"
cp "$K/examples/minimal_gold.json" "$W/gold.json"
python3 -B "$K/deck.py" inspect "$W/template.pptx" "$W/inspect.json"
# 按 inspect.json 把 plan/gold 的 layout 改成实际版式索引
python3 -B "$K/deck.py" index "$W/paper.txt" "$W/pages.json"
python3 -B "$K/adapt.py" apply "$W/plan.json" "$W/v1"
python3 -B "$K/preview.py" "$W/plan.json" "$W/v1" "$W/proof"
python3 -B "$K/review.py" "$W/gold.json" "$W/v1/talk.pptx" "$W/review" "$W/proof/talk.pdf"
python3 -B "$K/deliver.py" "$W/case.json" "$W/plan.json" "$W/v1" "$W/proof" "$W/delivery" --review "$W/review"
python3 -B "$K/contract.py" "$W/case.json" "$W/delivery/result.json" --output-dir "$W/delivery" --strict
```

若模板没有 `ph:0` 或没有合适版式，`adapt.py` 会报槽位/版式错误；按 `references/tools.md` 第 7 节修正。若题目要求其他 `result.json` 字段，以 `/input/case.json` 的 `output_contract` 为准，本目录的 `minimal_result.json` 只是平铺字段示意。
