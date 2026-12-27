# 对照基准：scientific-series-continuity（0 次模型调用）

## 协议

两条条件跑同一套 10 项机械检查，实现与样本公开在 `scripts/bench.py`。
模型环节在运行时由平台生图工具完成，本基准只覆盖其确定性的排版编译、
注册、校验与延续工作流。

- **条件 A（基线）**：无 Skill 的手拼做法——逐图手写 SVG，母版按固定间距
  摆放，只有标签文字，无 registry、无映射、无校验和、无预览渲染、无验证。
- **条件 B（本 Skill）**：`series.py plan.json build` 编译 → `series.py build`
  验证；`brief.py` 生成按母版去重的参考图生图请求（0 模型调用，仅备料）；
  修订走 `series.py next.json next --prior build` 延续工作流。

## 样本（自备合成母版，与平台正式案例无关）

| 样本 | 内容 |
|---|---|
| 初始 plan（2 图 5 节点） | LR 三节点链 + TB 两节点链，SVG 母版 ×2，resvg 出 PNG 预览 |
| prior 工作流 | 复制上次 build → fig2 改标签（声明 replace）→ 新增 fig3；另以未声明替换、风格漂移两个负向探针验证守卫 |

## 检查项

c1 清单完整（case_id/profile/roles 带来源与含义）；c2 链式布局（edges 为
有序链、count==节点数、方向生效）；c3 风格统一（全部图共用一套 style，
纸/墨/箭头互不相同）；c4 母版锁定（入库 + sha256）；c5 registry 映射
（plan+mapping+svg 摘要，mapping 带 center+sha256）；c6 标签可编辑（SVG
text 与 mapping 一致）；c7 预览渲染（同尺寸 PNG + renderer 记录）；
c8 独立验证（SERIES VERIFIED）；c9 延续守卫（未声明替换被拒、风格漂移被
拒、未触碰图逐字节不变）；c10 复跑确定；c11 系列契约审计（registry 与
plan 图稿一一对应、count==节点数、方向一致、总量一致）；c12 审计负向
拦截（方向漂移、节点总量漂移均被拒）。

## 结果（2026-12-23，云主机，Python 3.12.11，resvg-py 0.5.0）

| 样本 | 基线 | 本 Skill | 本 Skill 用时 |
|---|---|---|---|
| 初始 plan（2 图 5 节点，LR+TB） | 2/9 | **11/11** | 0.31 s |
| prior 工作流（替换+新增+负向探针） | 2/10 | **11/11** | 0.26 s |

适用项合计：基线 4/22 → 本 Skill **22/22**。基线只有"标签在 SVG 里、复跑
相同"通过；布局校验、母版锁定、映射注册、预览渲染、验证、延续守卫与
系列契约审计均为本 Skill 独有。

## 边界

- 本基准不含生图模型调用；模型环节按 SKILL.md 第 2 节在运行时执行。
  合成母版不冒充平台正式素材，不声称任何正式分数。
- 基线是"无 Skill 手拼 SVG"的机械模拟，不代表平台基础 Agent 的真实输出。
- 系列图风格延续、替换声明与逐项验收的口径以 SKILL.md 为准。

## 复跑

```sh
python3 scripts/bench.py --out _bench   # 产物: _bench/bench_report.json
```

---

## v8 系列统一基准（2026-12-27，`unify.py` + `verify_series.py`）

`scripts/bench_v8.py` 用 5 个纯文本合成案例覆盖公开 G01 形状与边界，
0 次模型调用：两图无素材、三图+tspan、两图+3 素材+扁平 `assets_map`（标签
回退 + `<symbol>/<use>`）、`terms.csv` 不翻译、CSS 变量/`rgba`/`hsl`/无属性组/
嵌套 `assets_map`+`required_counts`。每个案例跑 `unify.py` 与独立
`verify_series.py`，要求两边均 `status=ok`。另对素材案例做 3 个负向探针
（改科学文字、删 `style_spec.json`、断图标引用），要求独立校验返回非零并
指出对应检查。结果：**5/5 案例通过，3/3 负向探针拦截**；机器报告见
`assets/bench_v8_report.json`。合成夹具不代表平台正式输入，也不含生图调用。
