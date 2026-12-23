# 对照基准：paper-evidence-talk（0 次模型调用）

## 协议

两条条件跑同一套 11 项机械检查，实现与样本公开在 `scripts/bench.py`。
渲染用 LibreOffice 真实导出 PDF/PNG，不做任何模拟。

- **条件 A（基线）**：无 Skill 的典型做法——python-pptx 只填标题，无证据
  核对、无锁、无渲染复核。
- **条件 B（本 Skill）**：`deck.py` preflight/build/verify（论文引文绑定、
  锁与单位核对、母版锁定）+ `preview.py` 导出文本核对 + `review.py`
  源文优先复核表。

## 样本（自造模板与论文摘句，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| S1 单页 | claim + body 两字段（锁 "8 ms"、"Table A"，result，pt 28/22，min_pt 18）+ 复核表 + PDF |
| S2 双页 | measured 结果页 + method 页，逐页证据与复核 |
| S3 数字/单位页 | "20 °C 到 40 °C" 全部数字与单位锁定并逐项溯源 |
| S4 scaffold | 真实页索引→含数字/图表号的候选主张草稿→直接 build+verify（2 页） |
| 6 项负向探针 | 引文缺失 / 不支持的锁值 / 未锁定数字 / 字号过小 / 备注照抄 / claim 不可见 |

## 检查项

c1 计划预检（case/audience/时间预算/claim 可见）；c2 证据绑定（quote+
locator 在引用页、kind 合法）；c3 锁与数字（锁值被引文支持、无未锁定
数字、单位 token 有出处）；c4 模板完整（隐藏页、母版/版式/主题关系）；
c5 占位符绑定（模板槽位 idx/type 一致）；c6 备注生成（explain/boundary/
transition 齐全）；c7 审计复放（DECK VERIFIED）；c8 渲染文本（导出页数、
PDF 文本层含全部可见字段）；c9 复核表通过（issue 空 + PDF 已查）；
c10 六项负向探针全部拦截；c11 scaffold 主张抽取（候选含数字/图表号、
claim/quote/locator 在源页可定位、锁非空且见于 claim、草稿可直接
build+verify）。

## 结果（2026-12-21，云主机，Python 3.12.11，python-pptx + PyMuPDF + LibreOffice）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| S1 论文→单页（锁 8 ms / Table A） | 2/10 | **10/10** | 7.5 s |
| S2 论文→双页（measured+method） | 2/10 | **9/9** | 7.7 s |
| S3 数字/单位页（20–40 °C） | 0/9（基线不填 body） | **9/9** | 7.5 s |
| S4 scaffold（索引→草稿→建稿+核验） | 0/1（基线无此能力） | **1/1** | 0.5 s |
| 6 项负向探针 | — | **6/6 拦截** | — |

适用项合计：基线 4/21 → 本 Skill **29/32**。基线只碰巧保留标题与占位符
位置；证据绑定、锁与单位核对、母版锁定、渲染核对与复核表均为本 Skill
独有。

## 边界

- 合成论文摘句与平台正式案例无关；不声称任何正式分数；基线是"无 Skill
  填标题"的机械模拟，不代表平台基础 Agent 的真实输出。
- 渲染文本核对只能证明文字可提取，字体替代与视觉布局仍须人工看图。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
