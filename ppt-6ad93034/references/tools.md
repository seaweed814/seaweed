# 按需工具详细参数（ppt-6ad93034）

本文件是 SKILL.md 的附录：只有当任务确实需要对应能力时才查阅。主路径（scan→apply→verify 或 inspect→index→build→verify）写在 SKILL.md 正文，不必先读本文件。

## 真实模板与起始稿的常见情形

组织方固定案例提供真实可编辑母版/版式模板与实际起始稿，并固定听众、时长与页数，要求全来源与不确定性规则。开工前从 /input/case.json 与 task.md 按实际键名锁定：受众、语言、总时长或分钟数、精确页数或上限、模板与起始稿路径、导出格式；先回显锁定值再动稿，两者不一致以任务实际文件为准。

1. 改稿用 revise.py scan 原稿后按页建验收表，并用 python -B "$K/revise.py" map targets.json pages.json map.json 从真实论文索引为每页可见主张生成候选证据（共享数字/图表号/数值），sources 的 quote 与 locator 只能取自候选并逐字核对；生成分支先用 python -B "$K/deck.py" scaffold pages.json options.json scaffold.json 从真实论文索引生成候选主张草稿（options 写 case_id、audience、doc、doc_file、base、limit、seconds、min_pt，可选 exact），再修正 kind/result/notes/layout/slot/locator。数字只能取自草稿候选或逐字抄自页内原文，validate 会拒绝草稿外的数字。
2. 定量改动必须锁定完整数值与单位并在页内可搜索出处；备注不得复读页面文字；保留词不得在压缩时丢失（validate 强制）。
3. 交付 /app/output 时除合同文件外放入 diff.json（逐页改动证据）、speaker.md、render.json 与逐页 PNG（真实渲染）。渲染器缺失时在 result.json 状态字段如实写明未完成项，禁止伪造预览或声称已放映。
4. result.json 先原样填写 output_contract 全部字段与 case_id；合同存在内容/摘要字段时把每页 claim、来源定位、秒数与不确定性按合同层级填入，供评审不开文件直接核验。
5. 生成分支交付前运行 python -B "$K/deck.py" export plan.json build delivery [result.json] [contract.json]：生成 delivery/slides.json（页级证据审计）与 delivery/notes.md（讲稿）；传入 result.json 时校验 case_id 一致，传入 contract.json（从 case.json 的 output_contract 复制的键结构）时逐键比对，键不一致或 case_id 不符即失败，修正后才可交付。改稿分支以 diff.json 的页级 evidence 与恢复件满足同一核验。
6. 起始稿存在失效/凭空出处时，运行 python -B "$K/revise.py" autofix scan.json map.json draft.json fixed.json：对每页失效 sources 用该页候选证据机械替换（quote 取候选原句、locator 取共享图表号或句首六词，须能支撑该页全部改动锁与 result），并把超时页数重归一；任何页无候选或不满足锁支撑即整单失败、绝不静默放行。仅改 sources/seconds，改动内容不触碰；修复后再 apply 全套校验。
7. 模板多母版/无正文占位符：python -B "$K/deck.py" inspect template.pptx layouts.json 拿版式清单，options.json 加 "layouts": "layouts.json"，scaffold 自动按页选版式（首页标题版式、后续 content 版式、无占位符回退 id:N），依据写入 _scaffold.layout_basis；build 对 [母版,版式] 索引做双向越界校验。
8. 多来源论文+补充材料：分别 index 各 PDF 后用 python -B "$K/deck.py" mergeindex main=pA.json suppl=pB.json pagesM.json 合并（doc 键须与 options.json 的 docs 键一致），scaffold 逐页绑定来源 doc，preflight 按页核对。

9. 需要整页删除或调序时：python -B "$K/revise.py" struct ops.json <起始或上一版.pptx> <新目录>。ops.json 写 case_id、round、audience、base_sha256、before_pages、ops（{"op":"delete","page":N} 或 {"op":"move","from":a,"to":b}，位置按当前顺序 1 起算）与 expect（执行后原页码的顺序）。脚本校验页面载荷/备注/母版逐字节不变，expect 不符或越界即拒绝；改完的 talk.pptx 作为下一轮 scan/apply 的父文件。

10. 要改的是原生图表里的数值而不是文字时：写 plan（case_id、round、audience、base_sha256、before_pages、ops=[{"slide":N,"chart":K,"series":S,"expect":[旧值...],"values":[新值...]}]）后运行 python -B "$K/revise.py" chart plan.json <起始或上一版.pptx> <新目录>。expect 必须与当前系列逐值一致（容差 1e-9），否则拒绝且不落目录；产物 dest/{talk.pptx,charts.json,request.json}，charts.json 记 before/after 与回读的其余系列，未触及页的 slide XML 与母版哈希已校验不变。示例：`python -B "$K/revise.py" chart plan.json base.pptx out`。

11. 要换掉某页一张图（例如换成授权的新版原图）时：写 plan（case_id、round、audience、base_sha256、before_pages、ops=[{"slide":N,"picture":K,"expect_sha256":"旧图 sha256","image":"b.png"}]，image 可相对 plan 所在目录）后运行 python -B "$K/revise.py" picture plan.json <起始或上一版.pptx> <新目录>。旧图 sha 不符、替换图与旧图完全相同、或该图片部件被多张图共用时都拒绝且不落目录；产物 dest/{talk.pptx,pictures.json,request.json}，pictures.json 记前后 sha 与边框 [left,top,width,height] 并回读校验边框不变。

附：全角数字/标点（１２％・８１．３％）会在证据比对前按 NFKC 归一为半角；中文论文的图/表引用（图2、表1）与英文 Fig./Table 同等识别，map/autofix 候选与锁核对不受影响。
