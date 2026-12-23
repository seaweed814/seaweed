# 对照基准：academic-slide-revisions（0 次模型调用）

## 协议

两条条件跑同一套 11 项机械检查，实现与样本公开在 `scripts/bench.py`。
渲染用 LibreOffice 真实导出 PDF/PNG，不做任何模拟。

- **条件 A（基线）**：无 Skill 的典型做法——python-pptx 整段替换文字，
  无证据核对、无锁、无 diff、无快照、无渲染复核。
- **条件 B（本 Skill）**：`revise.py apply/verify/restore/pixels` 全流程 +
  `preview.py` LibreOffice 导出文本核对 + `deck.py` 指纹与证据绑定。

## 样本（自造单/双页起始稿，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| S1 单页 | 缩短结论句（保留限定短语 "on the bench"、锁定数字 "8 ms"），restore 回滚、像素级 diff、渲染文本核对 |
| S2 双页 | 第 1 页 result + 第 2 页 method 各一处修订，逐页证据绑定 |
| S3 scaffold | 真实页索引→含数字/图表号的候选主张草稿→直接 build+verify（2 页） |
| 5 项负向探针 | 不支持的锁值 / 未锁定新数字 / 过期 base_sha256 / 丢失限定短语 / 引文不匹配 |

## 检查项

c1 计划校验（round/base_sha256/证据 kind/时间预算）；c2 目标精度（命中的
shape+run 与 before/after 一致）；c3 证据绑定（quote 在源文、kind 合法、
refs 有效）；c4 数字锁（after 含全部锁值、无未锁定数字）；c5 限定短语
保留；c6 最小改动（包成员清单不变）；c7 快照回滚（recovered == base 散列）；
c8 像素范围（可见变化在目标框内、框外 0 变化）；c9 渲染文本（导出页数
匹配、claim 在 PDF 文本层）；c10 五项负向探针全部拦截；c11 scaffold
主张抽取（候选含数字/图表号、claim/quote/locator 在源页可定位、锁非空
且见于 claim、草稿可直接 build+verify）。

## 结果（2026-12-21，云主机，Python 3.12.11，python-pptx + PyMuPDF + LibreOffice）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| S1 单页单处修订（锁 8 ms） | 2/10 | **10/10** | 13.8 s |
| S2 双页两处修订（result+method） | 2/10 | **9/9** | 14.2 s |
| S3 scaffold（索引→草稿→建稿+核验） | 0/1（基线无此能力） | **1/1** | 0.5 s |
| 5 项负向探针 | — | **5/5 拦截** | — |

适用项合计：基线 4/21 → 本 Skill **20/22**。基线只在新文本里碰巧保留了
锁值和限定短语；证据绑定、包级最小改动、回滚、像素范围与渲染核对均为
本 Skill 独有。

## 边界

- 合成起始稿与平台正式案例无关；不声称任何正式分数；基线是"无 Skill
  整段替换"的机械模拟，不代表平台基础 Agent 的真实输出。
- 渲染文本核对只能证明文字可提取，字体替代与视觉布局仍须人工看图。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```
