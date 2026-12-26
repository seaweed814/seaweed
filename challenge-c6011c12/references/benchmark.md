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

## v6 扩展检查（2026-12-26，云主机 Python 3.12，resvg-py 0.5.0）

同一份 `scripts/bench.py --out <dir>` 在旧基准 22/22 之外新增 14 项确定性检查
（0 次模型调用），全部通过：

| 编号 | 检查 | 验证内容 |
|---|---|---|
| v6a | restyle 统一 | 已有 SVG 的颜色/字体/字号/字重/线宽/端点按映射归一后全部落入白名单 |
| v6b | restyle 文本保持 | 归一前后逐字文本多重集合不变，ID 与几何保持 |
| v6c | restyle 未映射拦截 | 未映射且不在白名单的颜色被非零拒绝并报出旧值 |
| v6d | stylecheck CSS 识别 | 仅在 `<style>`/内联 style 里的 off-style 颜色也可被检出、非零退出且落盘报告 |
| v6e | stylecheck extract 规范化 | 透明 PNG 先合成白底，抽出的主色规范为 #RRGGBB |
| v6f | compose SVG 验证 | 替换指定 ID 后原文本/其他 ID/viewBox 保持，`--verify` 通过 |
| v6g | compose 文本守卫 | 未授权删文本被拒；`allow_text_remove` 授权后按记录放行 |
| v6h | compose PNG 像素保护 | 底图授权框外像素零变化；未授权区域像素变化被拒 |
| v6i | contract 正样本 | output_contract 字段/类型、case_id、文件路径全部通过 |
| v6j | contract 负向 | case_id 篡改、缺字段、类型错误、路径不存在均被拒 |
| v6k | free 拓扑与 sidecar | `layout:"free"` 分支图构建通过，style.json/mapping.csv 与 registry 一致 |
| v6l | inventory | 输入目录只读盘点，SVG/PNG/JSON 元信息与实际一致 |
| v6m | compose 防擦除与复杂资产 | 透明 RGBA 底图 + `erase_bbox` + 含 defs/渐变 SVG 资产：像素保护区外零变化，`asset_mode=rasterized_from_svg`，patch 与栅格副本落盘 |
| v6n | compose prior 守卫 | 沿用 prior 同风格通过并记录 prior 摘要；风格漂移被拒 |

汇总：旧基准 22/22（基线在同一套 22 项上 4/22）+ v6 14/14 = 本 Skill 36/36。
v6 检查的基线列为"不适用"（基线脚本没有这些阶段），不计入 4/22 分母。
本基准仍为合成接口测试，不含平台隐藏案例与生图模型质量；边界见 SUBMISSION.md。

## v7 扩展检查（2026-12-26，云主机 Python 3.12，Pillow、numpy、resvg-py 0.5.0）

同一份 `scripts/bench.py --out <dir>` 在旧基准 22/22、v6 14/14 之外新增 12 项确定性检查（0 次模型调用），全部通过：

| 编号 | 检查 | 验证内容 |
|---|---|---|
| v7a | tspan compose 文本 | 嵌套 `<tspan>` 文本被完整抽取/保护，替换不丢文本 |
| v7b | contract 字段名列表 | `["case_id","figures",...]` 与 required 字典两种合同均能校验通过 |
| v7c | stylecheck 新属性 | font-style/text-anchor/opacity 等属性偏离白名单被检出 |
| v7d | compose expect 数量 | counts/min/max/required 正样本通过，缺量/超量被拒 |
| v7e | pngrestyle 抗锯齿 | 红→蓝后红残影像素 0、中心精确变蓝、边缘像素计入、目标色在白名单 |
| v7f | pngrestyle 守卫 | 不存在的源色映射非零退出且不留输出；无匹配不误伤文字边缘 |
| v7g | deliver 全套交付 | manifest→mapping→style→contact sheet→result 回填且合同通过 |
| v7h | deliver 未解析必填 | 未知必填不编造、保留已有字段、`--status complete` 非零退出 |
| v7i | deliver 仅 restyle | 无反编译注册表时从 style/文本生成 manifest 与 result，字段名列表合同通过 |
| v7j | series 素材审计 | 整册 `asset_counts`/`required`/`min` 与 registry 一致，漂移（a_body 2→1）被拒 |
| v7k | inventory hints | 嵌套文本、带路径的 JSON 字段候选、HEX 色、字体提及（含无冒号写法） |
| v7l | deliver 复制成稿 | 只复制最终 SVG/PNG+masters 并 `--work` 传入 build，仍正确匹配 compose 注册表 |

汇总：旧基准 22/22 + v6 14/14 + v7 12/12 = 本 Skill 48/48。v7 的基线列不适用（基线无对应阶段）。
另自备 3 图风格漂移 SVG 做端到端：inventory → restyle --style → stylecheck 0 off-style → 复制 masters → deliver（3 图 3 放置，style_source=输入 style.json）→ contract --strict 29 字段 0 warning。详见 SUBMISSION.md。
本基准仍为合成接口测试，不含平台隐藏案例与生图模型质量；边界见 SUBMISSION.md。

