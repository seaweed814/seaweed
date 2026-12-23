# 按需工具详细参数（ppt-c7b80f0d）

本文件是 SKILL.md 的附录：只有当任务确实需要对应能力时才查阅。主路径（inspect→index→build→verify）写在 SKILL.md 正文，不必先读本文件。

## 真实模板与起始稿的常见情形

组织方固定案例使用真实可编辑母版/版式模板、实际起始稿（需要改稿时提供），并固定听众、时长与页数，要求全来源与不确定性规则。开工前从 /input/case.json 与 task.md 按实际键名锁定：受众、语言、总时长或分钟数、精确页数或上限、模板与起始稿路径、导出格式；先回显锁定值再动稿，两者不一致以任务实际文件为准。

1. 用 python -B "$K/deck.py" scaffold pages.json options.json scaffold.json 从真实论文索引生成候选主张草稿（options 写 case_id、audience、doc、doc_file、base、limit、seconds、min_pt，可选 exact）。scaffold 逐页抽取含数字或图表号的句子并给出默认字段与时间分配；在此基础上改写备注、核对 kind 与 result、按模板盘点修正 layout、slot 与 locator。数字只能取自草稿候选或逐字抄自页内原文，preflight 会拒绝草稿外的数字。
2. 每页定量主张必须有页内可搜索出处；备注不得与页面文字同义复述；图注必须含出处并作为可见字段绑定同一来源（preflight/build 强制）。
3. 交付 /app/output 时除合同文件外放入 evidence.json（页级证据映射）、speaker.md（讲稿）、render.json 与逐页 PNG（真实渲染）。渲染器缺失时在 result.json 状态字段如实写明未完成项，禁止伪造预览或声称已放映。
4. result.json 先原样填写 output_contract 全部字段与 case_id；合同存在内容/摘要字段时把每页 claim、来源定位、秒数与不确定性按合同层级填入，供评审不开文件直接核验。
5. 交付前运行 python -B "$K/deck.py" export plan.json build delivery [result.json] [contract.json]：生成 delivery/slides.json（页级证据审计 + `timing` 块：total_seconds、budget_seconds、within_budget、逐页 end_seconds 累计）与 delivery/notes.md（讲稿）；传入 result.json 时校验 case_id 一致，传入 contract.json（从 case.json 的 output_contract 复制的键结构）时逐键比对，键不一致或 case_id 不符即失败，修正后才可交付。
6. 模板带多个母版/版式，或版式没有正文占位符时：先 python -B "$K/deck.py" inspect template.pptx layouts.json 拿真实版式清单；options.json 加 "layouts": "layouts.json"，scaffold 会按页自动选版式（首页选含标题的标题版式，后续页选含正文的 content 版式；无占位符版式回退到文本框 id:N 槽位），并把选择依据写入 plan 的 _scaffold.layout_basis。build 对 [母版,版式] 索引做双向越界与槽位校验。
7. 论文带补充材料等多来源时：对各 PDF 分别运行 index 生成 pages.json，再 python -B "$K/deck.py" mergeindex main=pA.json suppl=pB.json pagesM.json 合并（doc 键 = 冒号前的名字，必须与 options.json 的 docs 键一致）；scaffold 输出按页绑定各自 doc，plan.docs 包含全部来源，preflight 逐页核对来源页存在且 quote/locator 在对应文档页内。不带 doc 字段的单文件 pages.json 维持单来源行为。
8. 论文没有任何数字或图表号（纯定性）时，scaffold 自动回退到按句长抽句（plan 的 _scaffold.qualitative_fallback 为 true），主张句仍逐字取自源页，照常 build/verify；不要因为抽不出数字句就放弃或编造数字。

9. 想快速知道论文里哪些页有图/表、题注原文是什么：python -B "$K/deck.py" figmap paper.pdf figs.json → items=[{label("Fig. 1"/"Table 2"/"图 3"),page,caption,bbox,has_separator}]、skipped_mentions=[行内提及]、counts。题注行以 label 开头且后接分隔符或非动词文本；以 "Figure 1 shows…" 开头的行会被当成提及跳过，不进 items。

附：全角数字/标点（１２％・８１．３％）会在证据比对前按 NFKC 归一为半角；中文论文的图/表引用（图2、表1）与英文 Fig./Table 同等识别，锁与出处核对不受影响。

## 内容取舍完整示例与图表核对细则

**内容取舍示例，仅说明方法**。若原材料只支持室温测试台上的时钟差值，标题说明哪只钟滞后，正文给出共同触发基准和测量条件，证据区显示原表对应行和完整单位，备注引导观众先对齐触发沿再读差值。可接受“本次台架观察”，不接受“普遍更慢”。不从示意图曲线推算精确值。原材料没有误差时注明未报告。压缩时先去重复解释，再移次要细节到备注，不能把决定结论成立的条件藏进备注。分配每页秒数，实际计时与计划值分开。把备注写成口语，包含读图动作、可能的质疑和补证、下一问，不让每页套同一句局限。

**图表核对**。从结果句找出处，再从图注反查所属实验和面板。为裁图保留原页尺寸、裁框坐标、子图字母、图注短引及图像散列。多图同页逐图绑定，导出后指认同一图例和刻度。单页上有两幅图时页码正确仍可能裁错，务必对照缩略原页复核。表格按行名和完整列头定位，标清摘录，保留精度与脚注，优先原生单元格。分组、误差线或朝向不明时撤回相关断言。能被复算的数字另记输入、公式和舍入规则，未授权不换算。

## 模板路径补充细则

## 选择实际模板操作路径

先用 python -B "$K/deck.py" inspect template.pptx template.json 和同样的命令检查 start.pptx。看真实预览，核对母版、版式、主题、占位符 idx 与形状 ID、字体、画布和页脚。检查字体是否安装和支持所需字形。图稿和位置均从模板出发。

- 空页模板使用 create。若且仅若确认所有示例页均可丢弃且风格完全由母版提供，可在 create 计划提供 sample_template_sha256 和 discard_samples（原示例页数），只在内存副本移除。遇到节、交叉链接或需要保留的样例装饰时不用此选项。指定起始稿、带样例的模板用 edit，在副本内按 before 精确替换。原稿与目标模板不同时，先将原稿的每个可编辑对象按原页 ID 映射到目标模板槽位，在目标副本上迁移，保留原对象和新对象对照、备注、来源及删改原因，检查隐藏页和旧备注。必须按原稿修改的案例不能只参考原稿另起一份。需要增删、重排时按授权在工作副本用实际 Office 工具操作，留存原页→新页清单及源文件散列，检查交叉链接、编号和幻灯片关系；以已核准副本继续执行。
- 单段单样式槽位按 SUBMISSION.md 的 plan.json 写入。优先继承字族、字号、主题色、项目符号与页脚。不指定 pt 表示继承，仍需检查有效字号。数字、含单位的完整量、公式编号、方法名、限定词逐项放入 locks，refs 只指本字段依据，不把整篇论文作为一个引用池。原句翻译仅改叙述，锁定的事实保持原样。定量结论设 result 为 true，检查其来源类别，标题也适用。源页短引要连续且能定位；图注与数值在不同段时给多个 sources。计算派生值另附公式、输入、精度和复算记录，不冒充原文直接量。
- python -B "$K/deck.py" build plan.json build1 然后 python -B "$K/deck.py" verify plan.json build1。输出 talk.pptx 与 evidence.json，重开检查。立即保存已完成的证据和初稿。失败按页码、槽位修复，使用新目录重跑。不要删掉验证逻辑以通过。遇到模板缺槽、复杂文本、原生图表、多图、公式或母版序列化差异，改用支持该对象的原生编辑工具或在工作区写适配脚本，保留样式、链接和图层；做等价的字段级回读、母版关系和逐页预览核对。禁止整页截图伪装可编辑。不能满足的部分标明限制。
- 原图提取失败时，核对原 PDF 页的渲染裁切，不凭印象重画。按模板占位符等比容纳；多图按共同尺度对齐，必要时拆页或选关键子图并说明。长标题先减赘词再按意群换行，不能覆盖页眉或依赖自动缩字。页数已满时删低优先级内容，优先保住核心证据和边界。不得用缺图占位符当成品。

- 整页删除或调序属于**按需**能力（见文末索引），任务没要求就不要用。
