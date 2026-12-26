# SUBMISSION — academic-slide-revisions（ppt-6ad93034 / v5）

## 好任务

**任务**：把已有论文、补充材料、真实模板与起始演示稿，转成可编辑、可讲述、可逐页复核的学术 PPT；以及在多轮改稿中只做被授权的局部修改，保留模板约束与版本可回退。

**适用输入**：真实 `.pptx` 模板（可能带母版/多版式/样例页）、起始稿、PDF/UTF-8 文本论文或补充材料、`case.json`/`task.md` 给定的受众、语言、时长、精确页数或上限、输出合同、指定导出要求。**典型产出**：可打开编辑的 `talk.pptx`、逐页证据/映射（`evidence.json` 或 `diff.json`）、讲稿、真实渲染 PDF/PNG、`result.json` 与合同校验报告。

**不处理**：OCR 引擎开发、论文写作/文献综述、统计建模、图表美术排版、母版/主题设计；不虚构论文数据或用整页截图替代可编辑页。**价值**：学术演示的错误通常不是“字不够多”，而是数字/单位/限定词在压缩中被改坏、模板被覆盖、改完无法核对与回退。本 Skill 把证据、锁值、改动范围、版本与渲染检查做成可执行门禁，让改动可复核、可重跑。

## 好作品

**入口与资源**
- `SKILL.md`：压缩工作流（路由、证据规则、生成/改稿/交付命令、边界）。
- `deck.py`：模板生成与重排；`inspect` 查母版/版式，`index/mergeindex` 建论文页索引，`figmap` 找 PDF 图注候选框，`scaffold` 起草，`build/verify` 校验并写 `talk.pptx`/`evidence.json`，`export` 输出页级证据、讲稿并校验合同。支持 `create/edit/append` 三种模式、原生表格单元格、PDF 原图裁取、由 CSV/JSON 创建可编辑原生图表（column/bar/line/pie/doughnut）。
- `revise.py`：起始稿最小改稿。`scan` 列实际 run/段落与指纹；`apply/verify` 只改获准 XML 节点并验证包内其他成员不变；`restore` 回退；`struct` 整页删/排；`chart` 改已有原生图表数值；`picture` 换单图；`map/autofix` 修复来源；`pixels` 查未授权页像素变化。v5 新增跨多 run 的**整段改写**（`para` 字段，首 run 保留格式）与 notes 整段改写。
- `preview.py`：调用 LibreOffice（或接受真实导出 PDF）逐页渲染 PNG，并检查每个可见字段文本在 PDF 文本层中可找到；`render.json` 记录字体与页尺寸。
- `contract.py`：按 `case.json` 的 `output_contract` 校验 `result.json` 字段/类型/NaN/路径存在；`--scaffold` 仅给未完成骨架。
- `assets/plan.template.json`、`assets/request.template.json`：可直接改值的 JSON 骨架；`examples/README.md` 给一组可实际跑的合成最小示例（输入、命令、示意输出，均明确非正式案例）；`references/tools.md` 给按需工具参数；`scripts/bench.py`、`scripts/bench_v5.py` 为自造样例回归基准（与平台正式案例无关）。

**关键判断规则**
1. 任何 quote/locator 必须在所引物理页文本中可搜（NFKC 归一）；`result:true` 只允许实测/模拟/理论来源；字段每个数字必须进入 `locks` 且能在引用中核到；压缩不能丢 `retain`；改数必须说明原因。
2. 生成每页 `claim` 必须是可见字段文本；备注不复读正文，备注数字必须来自引用原文。模板/版式直接用真实文件，`append` 保留模板样例页与备注，`verify` 逐字节核对已有页不变。
3. 改稿必须用上一版真实指纹与精确 `shape/run` 或 `shape/para`；同一形状不混用；失败结构化写 `failure.json/FAILED.txt` 且不落半成品；模板、母版、布局不变。
4. 交付必须经过真实渲染和 `contract.py`；未完成/未验证项如实写入结果，不把计划当完成。`figmap` 返回的是需要目视确认的候选框；仅有位图时不得造数。

**复用方式**：`SKILL.md` 的路径可直接作用于新案例；将 `K` 指到 Skill 目录，按实际 `case.json` 改 `docs/base/audience/limit/seconds`；`assets` 两份骨架改值即用。脚本无模型调用、无网络依赖、无随机种子，输出带输入/计划/结果 SHA-256 与版本字段。

## 好效果

**实际做过的验证（合成样例，不是平台分数）**
- `python3 -B scripts/bench.py`：同 12 项机械检查下，基线（整段替换模拟）4/20，本 Skill **24/24**；负向探针 5/5 拦截；原生图表改值 3/3、换图 4/4、两轮链式改稿+仅改备注 5/5、结构化失败 8/8、模板骨架 5/5、整页结构编辑 2/2。渲染用本机 LibreOffice 真实导出 PDF/PNG；结果见 `assets/bench_report.json`。
- `python3 -B scripts/bench_v5.py`：v5 新能力 **8/8**——跨多 run 整段改写 apply/verify/restore 与格式/备注保护；错误 before 与 run/para 混用拒绝；CSV 原生图表 build/verify/export 与回读；缺数据/缺图注字段拒绝；PDF 图注候选框（图上方 raster 图片，`confidence=high`，预览存在）；scaffold 标题+正文拆分；append 模式保留模板已有页与备注；合同校验（合法、缺字段、类型错、缺文件、NaN 均按预期）。
- 另手工验证：多轮链式 apply/verify/restore 指纹一致；`preview.py` 对生成稿和改稿导出 PDF/PNG；`revise.py pixels` 未授权页/仅备注页零可见变化；`figmap` 在合成 PDF 上正确定位 Figure 1 并生成预览；模板 append 模式导出 `slides.json` 使用实际页码。

**仍会失败或有限制**
- 没有内置 OCR；扫描件、双栏、复杂公式需先用环境 OCR/原页渲染核对，否则只能标缺失，不能保证逐字准确。
- `figmap` 依赖 PDF 文本块/图片块结构，图注与图被拆块、旋转页、复杂多面板时 rect 可能不准，必须目视调整；不能自动判断图内语义。
- `chart` 只支持五种基础类型（不处理组合图/双轴/误差线）；无法从位图取数时明确拒绝而不是猜数。
- 特殊对象（组合、SmartArt、公式、图层）超出脚本范围，需原生工具处理并记录映射；LibreOffice 与目标 PowerPoint 的字体渲染可能不同，最终需按目标软件复核。
- 这些检查只证明结构、证据、锁值、版本和可提取文本；科学结论是否成立仍需作者对原文语义负责。平台正式案例的结果与分数不在本地测试范围内，本文件不声称任何平台分数。
