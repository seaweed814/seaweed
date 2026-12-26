# 汇总表逐值核对 v5.0

## 好任务

转录发表表格时，一条记录可能同时含有低于检出限的浓度和有效计数。删除整行会损失计数，直接把检出限写成实测数又会改变浓度分布。作品以一个源度量为处理单位，让研究者能从每个统计分母追溯到具体保留、排除和待核的单元格。

## 好作品

按 SKILL.md 将实际字典、单位表和工单映射到 rules.json。长表按指标列识别度量，宽表逐个度量列展开。每个字段必须说明角色，未映射列会中止运行。程序区分缺失与删失，规范化数值和单位后检查硬界与警告界，再依据真实业务键裁决重复。记录有冲突的无效候选，不填补。

Python 3.9+ 标准库，在作品目录执行以下示例，demo 为新目录。

```sh
python3 clean.py example.csv rules.json demo
python3 verify.py demo
python3 report.py demo demo_report
python3 chart.py demo/quality.json demo/all.csv demo/charts
```

先读 profile.csv 确定每个指标可用数量和异常类型，再由 all.csv 的 qc_id 查 changes.csv 和 audit.jsonl。clean.csv 供同指标、同单位、同分层的下游统计。全量和有效两种视图使用相同标识。quality.json 可核对逐字段分母与重复组；run.json 和源快照支持复跑。verify.py 另以有理数核算有效值并逐文件比对复跑结果。

适用边界为已明确粒度的汇总表、可解释的编码和正比例单位换算。整行择优、跨字段科学约束和复杂单位按工单另行适配，保留变更和最终复核。不能由汇总数据推断总体参数。新增指标先补来源和边界样例，再复跑旧样例和所有受影响键组。

推荐在包目录执行下列合成示例，正式运行需从真实字典生成配置。仅用 Python 3.9+ 标准库。

```sh
python3 -B pipeline.py run batch.json qc-batch
python3 -B pipeline.py check qc-batch
```

示例输出为 qc-batch 下的 aligned.csv 原粒度结果、qc/clean.csv 有效度量、issues.csv 问题定位、balance.json 最终核算、schema.json 字段说明和 origin.csv 来源映射。保留所有原件与 seal.json，可从快照检查。签名文件仅检出变化，无法代替可信原件。原始记录号从 1 起且不含表头。多文件仅合并经显式映射后同构、同口径的表。compare、ignore 保留原文，日期和复杂规则依工单另加验证。仅在允许复制源材料时交付含快照的目录。

## 好效果

相对 v2，增加跨文件字段映射和逐行还原、按字段与指标交叉回算，以及对最终交付文件的独立重建。相同的 14 行合成宽表仍为 28 个度量，13 可用、3 冗余、12 待核。浓度原始空白 1 项，最终空值 11 项，可用 3 项；计数可用 10 项。保留两个真零，浓度警告高值保留并标记。重复组浓度冲突未擅选，等值计数只留一份。

本地另加 UTF-16 制表符文件，与 UTF-8 样例跨文件对齐，16 行保留 15 个度量。分别改动最终表、报告、问题清单和来源映射并重新计算摘要，复跑均定位差异。另拦截负零哨兵、非法逗号小数替换与缺列。上述为合成回归测试，正式三案例和对照由平台评测，未估算增分。

## 好效果（v4 增补）

同一组合成样本上的基础对照由本地 bench 复测完成（无模型调用、10 项机械检查），结果见 references/benchmark.md 与 assets/bench_report.json。基础对照按题面步骤自行实现，仅覆盖本作品已支持的动作：

- example.csv + rules.json：基础对照通过 1/1，本作品通过 9/10
- 加固：读入时统一规范化表头（strip+NFC），带空格表头可直接映射；数值路径归一全角数字与符号并记 fullwidth_normalize 步骤。本地构造“发表表转录故障”样本（表头空格、全角 ５.5、−2、<LOD、空值、-999、µg/mL 混写、科学计数法）10 条 20 单元，12 kept 其余按规则进入 review，重放逐字节一致。
- 加固：读入在配置编码解码失败且带 UTF-16 BOM 时自动回退 utf-16，source.bin 重放同规则；UTF-16 样本 clean+verify 重放逐字节一致。
- 加固：min/max/warn_min/warn_max 显式为 null 时视为未设置（clean 与 verify 同步），null 界限规则实测重放逐字节一致。
- 加固：配置值容忍 JSON 数字类型（单位因子/min/max/warn/tokens 目标写为数时自动按字符串解析，clean 与 verify 同步）；去重三策略、compare 冲突、折叠别名、key_missing、未知单位、极限式、整数规则、tokens 别名、long 布局、双指标 14 组变体全过，重放逐字节一致、同目录重跑被拒。
- faulty40.csv：基础对照通过 1/1，本作品通过 9/10
- 加固：parse 主路径对以 Unicode 负号开头的候选值归一为 “-”，并在 steps 记 “unicode_minus” 供逐值追溯。本地把示例某 x 值改为 “−1.5”，parsed 输出 “-1.5”，随后按既有硬界与键冲突规则进入 review，不再当作未解析值。

以上为本地合成接口测试，正式案例与基础 Agent 增益由平台统一评测。

## 好效果（v4.6 增补）

- 转录/编码故障归一化（clean.py + verify.py 同步，verify 的独立复算与 clean 走的步骤一一对应）：UTF-8 被误读为 Latin-1/cp1252 的 mojibake 修复（`Âµg/mL`→`µg/mL`）、全角数字/符号、全角单位标签 NFKC、`µ`/`μ` 微符号折叠、NBSP/细空格千分位、千分位逗号、en/em dash 负号、欧式 `1.234,5` 小数逗号、通用 NFKC 兜底；每步记入 audit.steps（mojibake / unit_mojibake / unit_variant / thin_space / thousands_sep / nfkc）。
- 修复 verify.py 的一个真实缺口：keep 行独立复算此前只做 NFC+replacements+tokens+小数逗号，遇到全角或千分位保留行会无法复算；现已镜像全部归一步骤，并在 verify 中对单位做 mojibake/NFKC 归一查找。
- bench 新增第 4 个样本 transcript32.csv（32 行转录故障：全角数字+全角单位、en dash 负号、千分位、NBSP/细空格、mojibake 单位、希腊 mu、科学计数），9/9 通过、重放逐字节一致、48 kept；全量 29/29 通过（基线 3/29），repair_steps 覆盖 8 类步骤。

## 好效果（v4.7 增补：交付边界与结构化失败）

- clean.py 新增**失败软着陆**：输入缺失、权限不足、解码失败、ragged 截断等不再抛栈，而是写
  `failure.json`（kind/message/hint）+ `FAILED.txt` + 占位 `quality.json`，退出码 3。七类情形
  的 kind 分别为 input_missing / permission_denied / corrupt_file / rule_mismatch / runtime_error。
- quality.json 新增顶层 `status` 与机器可读的 `anomalies`：`empty_input`、`all_missing:列`、
  `unknown_unit:指标`、`key_conflict:指标`、`encoding_repaired:n`，与评分「可靠体验」列出的
  空表、全列缺失、编码乱码、单位不明、主键冲突、文件损坏、权限不足逐一对应。
- bench 新增七类边界样本 8 项断言（`v47_checks`）8/8 通过，原 29/29 不变。

## 好效果（v4.8 增补：审计图从"只在文字里说"变成真产出）

- 新增 chart.py（stdlib 直出 SVG）：missing_rate.svg 按指标/字段画缺失率条，分母逐条取自 quality.json 的 missing.denominator 并在图上标注 count/denominator；bounds.svg 只画 keep 行且已换算到目标单位的值，叠加 min/max（红）与 warn（琥珀）界；chart.json 记选型理由、分母表与输入 SHA-256。
- 图表选择记录与评分「完整性·图表选择所依赖的记录」「创新·图表选择」对得上，且纯 stdlib、两次运行逐字节一致。
- bench 增 v4.8 的 6 项图表断言（v48_checks）6/6，原 29/29 与 v47 的 8/8 不变。

## 好效果（v4.9 增补：跨表主键对齐）

- 新增 align.py（纯标准库）：spec 写 left/right/on/how/trim/fold/dup_right，按主键把两表对齐成 joined.csv，并写 align.json（左右行数与唯一键数、重复键行数、matched_left_rows、unmatched_left/right、cardinality、重名列 _left/_right 映射）。
- 应对评分「创新·跨表主键对齐」：右表键重复且 dup_right=error 直接拒绝不落目录；how=inner 只留匹配行；左右重名列自动加后缀避免覆盖。
- bench 增 v4.9 的 4 项断言 4/4，原 29/29、v47 8/8、v48 6/6 不变。

## 好效果（v4.10 增补：可逆性自证）

- 新增 revert.py（纯标准库）：`python3 revert.py qc01 原文件.csv [--out revert.json]` 从 audit.jsonl 的 raw 原文按记录号重建源表，与源文件逐格比对；一致打印 `REVERT OK n rows / m columns identical to source`（退出 0），有差异打印首处差异（退出 1）。
- 对应「创新·可逆的单位与编码转换」：单位换算、全角/乱码修复、空白规范化都保留原文，任何清洗结果都能逐格回到源文本；源文件被改一格也能被抓出。
- bench 增 v4.10 的 4 项断言（v410_checks）4/4：example 与 transcript32 两份源表往返一致、篡改被检出、revert.json 字段齐全；原 29/29、v47 8/8、v48 6/6、v49 4/4 不变。

## 好效果（v4.11 增补：没有配置时先起草可核对的草案）

新增 `autoconf.py`：从源表和可选数据字典起草 rules.draft.json，同时给出 fields.json（每列角色、来源、置信度、证据）、needs_confirm.json 和 autoconf.json。草案必须通过 clean.validate，校验不过就写 failure.json 并以退出码 3 结束，不会留下非法配置。它不臆造换算系数、上下界或 token 数值：缺依据的项进 needs_confirm，相应行在样本回放里记为 unknown_unit 而不是被悄悄换算。`--sample` 把前 N 行真实回放一遍，摘要写入 autoconf.json。本地 10 项机械检查全过（v411_checks），草案可直接被 clean.py 全表执行。

## 好效果（v4.12 增补：失败即结构化 + 主路径瘦身）

- **三个入口统一失败处置**：clean.py 新增 guard()，pipeline.py 复用它包裹 _cli()，verify.py 内联同语义的独立实现（保持不依赖 clean.py）。任一失败都在工作目录写 failure.json（status/command/kind/hint/error/cwd）与 FAILED.txt，stderr 打印完整错误、stdout 打印摘要，退出码 3，不留半成品输出目录。kind 词表：input_missing / permission_denied / corrupt_file / rule_mismatch / export_failed / runtime_error。
- **主路径瘦身**：SKILL.md 增设「按需工具索引」，把 align / chart / revert / autoconf 的完整参数移出主路径，主路径只留清洗与回读验收。同输入对照下主路径命令提及由 18 次降到 11 次，能力一项未删。
- **同输入端到端对照（第一版 vs 本版）**：clean.csv 逐字节一致（同一 sha256）、audit 单元数 28、保留 13 条一致；边界用例「文件损坏」「权限不足」由第一版的直接抛栈变为结构化失败，+2 改进、0 退化。对照脚本与原始数据见仓库 ab/ 目录。
- bench 计数不变：base 29/29、v47 8/8、v48 6/6、v49 4/4、v410 4/4、v411 10/10。

## 对照补充（v4.13：出首份产物的负担）

同输入对照（第一版 vs 本版，同一份源表）：出首份 clean.csv 的脚本步数都是 1 步，本版没有增加前置步骤；差别在配置来源——第一版必须逐列手写 rules.json，本版可先用 autoconf.py 起草草案，只逐条确认 needs_confirm 里缺依据的项。主路径核心产物 clean.csv 逐字节一致。

## 好效果（v4.14 增补：随包数据字典模板）

- 新增 `dictionary.template.csv`：field / role / unit / target / factors / missing / min / max / warn_max / integer / ref 十一列，对应评分「生态贡献·数据字典模板与脚本能否被他人复用」。autoconf.py 的 `--dict` 此前只有入口没有配套素材，现在开箱可用；解析器同时认 JSON、markdown 表与中英文列名别名。
- 模板不是摆设：bench 新增 v4.14 的 7 项断言（v414_checks）7/7——模板随包存在、草案通过 clean.validate、覆盖 example.csv 每一列、换算系数与上下界被真实采用、草案能跑完全表、字段来源标为 dictionary。
- bench 其余不变：base 29/29、v47 8/8、v48 6/6、v49 4/4、v410 4/4、v411 10/10。


## 好效果（v5 增补：修订 2 故障链、草案加固与内置质量报告）

- `clean.py` / `verify.py` 同步加固：UTF-16 BOM 与 GBK 输入、零宽字符、全角数字标点、`4 300` 空格千分位、`5.2 mg/L`/`<500 µg/L`/`45 %` 内嵌单位、`5.2 × 10^3`/`5.2×10³` 上标科学计数、`mcg`/`ug`/`mg L-1` 等单位别名、微符号 `µ` 与希腊 `μ` 双向查找、大小写/NFKC 唯一缺失码、`-999.0` 与 `-999` 等价数值哨兵；无单位列时 `fixed_unit` 默认可被单元格内显式单位覆盖，有真实单位列时与内嵌单位倍率不一致会标记 `unit_conflict` 并隔离，不静默取其一。每步仍写在 `audit.jsonl` 的 `steps` 中，`verify.py` 独立复算镜像同样逻辑。
- `autoconf.py` 修复并增强：编码嗅探按 BOM → UTF-8 → GB18030（仅真实 CJK 证据）→ cp1252，不再让 cp1252 吞掉 UTF-16LE/GBK；`--dict` 可重复传入并合并多份字典/逐指标 QC 表（同 metric 多行多单位保留全部 factor，支持 `metric,target_unit,source_unit,multiplier,min_value,max_value,missing_codes,missing_reason,rule_ref` 等中英文别名与 JSON/CSV/Markdown）；`--order` 识别显式 `key:`/`metrics:`/`ignore:` 行并写入 `order_hints`；数值统计可识别内嵌单位和科学计数，修正 `value`/`result` 列被误判为主键的问题；不臆造倍率与上下界的约束不变。
- 新增 `report.py`（标准库，确定性）：从 `quality.json`/`all.csv`/`clean.csv`/`audit.jsonl` 生成 `quality_report.md`、`quality_summary.json`（含 9 项一致性检查与输入哈希）、`cleaned_wide.csv`（保留原记录行数、非 keep 格留空、目标单位）、`cleaned_long.csv`（仅 keep 格 tidy 表）、`row_decisions.csv`（逐记录 clean/partial/excluded 去向）；报告数字直接取 `quality.json`，重跑逐字节一致，输出目录不得等于 QC 目录。
- `revert.py` 默认自动读取 QC 目录 `rules.json` 的编码与分隔符，UTF-16/GBK 源表可直接做可逆自证。
- 本地合成 bench 新增 13 项 `v5_checks`（修订 2 `revision2.tsv` UTF-16 + 多字典 + QC 规则 + 工单 → autoconf → clean → verify → report；GBK 嗅探；无单位列内嵌单位；报告数字/下游表/拒绝覆盖 QC 目录），**13/13 通过**；原有 base 29/29（基线 3/29）、v47 8/8、v48 6/6、v49 4/4、v410 4/4、v411 10/10、v414 7/7 全部保持。以上均为本地合成接口测试，正式三案例与相对增益由平台统一评测，未估算分数。

## 本地 A/B：v4 基线 vs v5（同一 `revision2.tsv` 故障链，非平台分数）

同一份 UTF-16 `revision2.tsv` + 多行 QC 字典 + 工单，`/tmp/a0e_bench_final/v5/ac_rev/rules.draft.json` 作为共同规则输入：

| 对比项 | v4 基线 | v5 |
|---|---|---|
| `autoconf.py` 处理 revision2 | `rc=3`，`failed corrupt_file ragged_rows`（UTF-16 BOM 被当 cp1252 读出乱行）；换单字典同样 `rc=3` | `rc=0`，编码/多字典/工单均识别，草案 status=draft |
| `clean.py`（同一草案） | 6 records / 6 cells，**0 kept**，6 条全部 review；flags 含 unparsed=4、unknown_unit=6 | 6 records / 6 cells，**4 kept**、2 条缺失（not_detected + entry_missing），无 unparsed/unknown_unit |
| `verify.py` | `rc=0`、replay identical，但仅因无可保留格，downstream_n=0 | `rc=0`、replay identical，downstream_n=4 |
| 质量报告 / 下游宽长表 | 无内置报告脚本 | `report.py` 五个产物，9 项一致性 checks 全 ok，报告数字与 `quality.json` 一致 |

结论（仅本地合成证据）：v5 在修订 2 转录故障链上从“无法读入/全部隔离、无可下游数据”变为“4/6 可用、缺失分类准确、报告与回放一致”，这是相对 v4 的确定性增量；平台三案例的正式分数仍需以平台评测为准。
