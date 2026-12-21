# 对照基准：academic-template-transfer（0 次模型调用）

## 协议

两条条件跑同一套 10 项机械检查，实现与样本公开在 `scripts/bench.py`。
渲染用 LibreOffice 真实导出 PDF/PNG，不做任何模拟。

- **条件 A（基线）**：无 Skill 的典型做法——python-pptx 往模板加页、只填
  标题，无证据核对、无母版锁定、无审计、无渲染复核。
- **条件 B（本 Skill）**：`deck.py` preflight/build/verify（母版/版式/主题
  关系、占位符绑定、锁与单位核对）+ `adapt.py` 继承审计 + `preview.py`
  导出文本核对 + `review.py` 源文优先复核表。

## 样本（自造模板与起始稿，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| S1 create 单页 | claim=证据、备注三要素 + 引文、复核表（cue/keep/forbid）+ PDF |
| S2 create 双页 | measured 结果页（锁 8 ms、result）+ method 页，exact=2，min_pt=16 |
| S3 edit 模式 | 跨稿继承（start+start_hash+routes 全覆盖）、before/after 文本与备注 |
| 6 项负向探针 | 引文缺失 / 不支持的锁值 / 未锁定数字 / 字号过小 / 备注照抄 / claim 不可见 |

## 检查项

c1 计划预检（case/audience/时间预算/claim 可见/备注三要素互异）；
c2 证据绑定（quote+locator 在引用页、kind 合法、refs 有效）；c3 锁与数字
（锁值在文本且被引文支持、无未锁定数字、单位/引用 token 有出处）；
c4 模板完整（隐藏页、版式/主题关系、画布）；c5 占位符绑定（模板槽位
idx/type 一致、位置未动）；c6 备注生成（explain/boundary/transition 齐全）；
c7 审计复放（INHERITANCE VERIFIED）；c8 渲染文本（导出页数、PDF 文本层
含全部可见字段）；c9 复核表通过（issue 空 + PDF 已查）；c10 六项负向探针
全部拦截。

## 结果（2026-12-21，云主机，Python 3.12.11，python-pptx + PyMuPDF + LibreOffice）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| S1 create 单页 + 复核表 | 2/10 | **10/10** | 8.1 s |
| S2 create 双页（锁+result） | 2/10 | **9/9** | 8.0 s |
| S3 edit 跨稿继承 | 0/9（基线无 routes 概念） | **9/9** | 8.2 s |
| 6 项负向探针 | — | **6/6 拦截** | — |

适用项合计：基线 4/19 → 本 Skill **28/28**。基线只碰巧保留标题与占位符
位置；证据绑定、锁与单位核对、母版锁定、审计复放、渲染核对与复核表均为
本 Skill 独有。

## 边界

- 合成模板与起始稿与平台正式案例无关；不声称任何正式分数；基线是"无
  Skill 填标题"的机械模拟，不代表平台基础 Agent 的真实输出。
- 渲染文本核对只能证明文字可提取，字体替代与视觉布局仍须人工看图。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
