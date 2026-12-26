---
name: aggregate-table-qc
description: 按工单和逐指标字典清洗已发表科研汇总表的转录错误。适用于宽表或长表的缺失与删失分类、异常判定、真实主键去重、数值和单位规范、逐字段质量报告与可复跑交付。
---

# 汇总表逐值核对 v5.0

## 先确定交付口径

先把工单逐条转成机器可核的验收表，列为要求原文、文件及行号、适用字段、执行规则、结果路径、复算式、异常处理。读完真实字典和约束再运行。优先写出符合案例字段名、枚举和原始顺序的结果表及 result.json，勿以示例名替代。如果任务要求保留全部原值和清洗值，必须同时交两列或按指定结构并列，不能拿筛选子集替代原表。每个指定输出都要实际打开复读。先完成必交表，再做可选诊断。闭合输出契约时辅助文件留工作区。

### 修订 2 工单的 6 步最短路径（v5）

隐藏案例若是已发表汇总表的转录件并显式注入存储/编码故障：**不推断总体统计、不插补缺失/无效源值、不寻找不存在的 quality-gold 文件**；评分按实际输出与隐藏 provenance 对照，务必保留原值、步骤和逐格去向。

1. 读 `/input/case.json`、`task.md`、`output_contract`、工单、数据字典、逐指标 QC 规则和全部源表；先写清必交文件名与字段。
2. 直接起草规则：`python3 -B "$S/autoconf.py" 源表 --dict 字典1 [--dict QC规则2] --order 工单 --out ac01 --sample 200`。`--dict` 可重复（支持 JSON/CSV/Markdown、多行同指标多单位 QC 表合并）；`--order` 识别 `key:` / `metrics:` / `ignore:` 行（中英文标签）。UTF-16 BOM、UTF-8、GB18030、cp1252 自动嗅探。
3. 逐条处理 `needs_confirm.json`，把 `rules.draft.json` 复制为本次配置；重点核对 `key`、`units` 倍率、`missing` 原因、`min/max/limits`、`integer` 和指标名，不得沿用 `rules.json` 示例阈值。
4. 全量运行 `python3 -B "$S/clean.py" 源表 配置.json qc01`，再跑 `python3 -B "$S/verify.py" qc01`。UTF-16/GBK、BOM、乱码、全角、微符号 μ/µ 对称、`5.2 mg/L`、`<500 µg/L`、`45 %`、`5.2 × 10³`、`4 300`、`-999.0` 等价哨兵、大小写缺失码都已逐格留步骤；未知单位仍 review，不猜倍率。
5. 生成质量报告与下游表：`python3 -B "$S/report.py" qc01 report01`（输出目录必须不同于 qc01）。得到 `quality_report.md`、`quality_summary.json`、`cleaned_wide.csv`（保留原记录行数，非 keep 格留空）、`cleaned_long.csv`、`row_decisions.csv`；数字与 `quality.json` 自动核对。
6. 按工单/`output_contract` 把最终文件放入 `/app/output` 并写 `result.json`。如要求别的宽表列名或空值写法，在 report 结果基础上写小适配并重新回读计数；如要求原行数，禁止只交 clean 子集。

先用真实输入各取一种正常值、故障、边界、零、重复和冲突，依据字典独立写下预期单元格及理由，再跑程序比较。没有某一类就记录未观察到，不能注入正式输入。对存储故障只逆转有明确证据的字符、格式或单位损坏。优先核查文本型数值、科学计数法、窄空格、单位标签及倍率是否已在上游转换，禁止二次换算。明确区分可恢复编码错误、源表本来为空、解析失败、违反 QC 和语义待核。每个指标单独核验修复顺序，先判原始哨兵，再按授权修复，再判修复后哨兵，再换算和判界。不得用替换规则改变合法数值。

### 默认执行路径

当真实任务是同一粒度的单表或多表时，从 batch.json 和 rules.json 生成本次配置。batch 的 files 按有据的优先级排列，path 相对配置文件，写明版本、编码、分隔符和表头一一映射，fields 逐列写语义、类型、规则及可定位依据。原文件每一列都须映射。禁止将不同研究口径碰巧同名的列强拼，禁止把不同批次或时间点认作重复。字段类型是声明，日期时区、有前导零的编码和数值范围须按字典单独断言。优先执行下方 pipeline，再用基础脚本处理不适合批处理的任务。若原输入或输出不是该接口，在工作区写明确的双向适配代码，不要花时间把工单硬套示例。

1. 检查 sources.json 和 origin.csv 的文件序号、源记录号、行尾及摘要。按合并后的 record 和 field 关联 qc/audit.jsonl，逆查源列用 files.map 的逆映射。原始字节保存在 input-N.bin。一个记录可产生多个度量，不能拿度量数当源行数。
2. aligned.csv 保持标准表头和记录顺序，键规范化，未纳入的度量为空，单位列显示目标量纲，原单位查审计表。它是逐行复核视图，可能仍有重复键。下游使用 qc/clean.csv 的 qc_value，按业务键、qc_metric 和 qc_unit 分层，按 schema.json 解释数据类型。固定单位看 balance.json 的 fixed_targets。若需完整配对，先核对统计粒度与配对条件，再按真实键内连接并分别报告配对前后分母，禁止把来自不同重复行的度量直接拼成同一观测。
3. issues.csv 给出待核、冗余和保留警告的源位置。balance.json 从落盘结果按列×指标回算可用数、终态空值、零值、范围、实际换算和冲突组。最终空值包含冗余与不合格，不能作原始缺失率。各类原因见 states 和 qc/profile.csv。零分母返回未定义。若改成交付专用格式，按源坐标和最终字段重建对应关系，逐格反查值、单位、状态与唯一性，重算分母，保留差异清单，不能直接引用适配前的报告。
4. 数值型字段检查有效位、零、上下界、最大最小及异常行的前后变化，分层太薄时只报范围。仅在工单要求时选用同单位点图查看高值，或按字段画缺失率并标注分母。标明汇总表不支持独立样本假设，避免越界推断。查询失败记录表名、字段、只读语句和错误，不能把失败当成空集。无需查询时写不适用。脚本失败看 FAILED.txt，保留失败版本，修正后用全新目录全量复跑。

## 从工单出发

在 Harbor 中先读 /input/case.json、实际 task.md 和 output_contract，再打开工单、数据字典、逐指标 QC 表及全部源数据。列出每个输出路径、字段、类型、枚举、排序、行数约束、空值写法及证据要求。以实际文件为据，不能从文件名或示例推测答案。不寻找隐藏评测资料。原件只读，在 /app/work 操作，最终可复核文件进 /app/output。工具安装在 /skills/weekly-skill。预算 64 次请求、900 秒。尽早保存可用的部分成果，预留时间从最终文件独立回读。

**清洗单位是源表一个度量单元格。** 先确定最终应保留的行和列。每个候选值必须能回指文件、表、原始记录号、字段、原文、字典条目和处理理由。汇总数不代表个体观测。不插补、不按常识猜小数点、不用原论文数字替换无效或缺失源值、不从汇总表推断总体统计。工单指定的字段、规则、优先级、文件名和输出结构优先于此工具的通用默认值。

## 先写映射再执行

1. 对每份输入记录 SHA-256、版本、编码、分隔符、表头及行数。抽查首尾、异常行、引号内换行、微符号和负号。严格解码，发现乱码先核对字节和来源编码，保留修复前后的往返证据。不要用自动类型推断读取标识、日期和空值。若有论文，定位实际表号、页、行列及脚注，说明与转录不一致的位置。
2. 建立字段清单，逐列记录原名、语义、类型、角色、约束、动作、规则来源文件及行号。对照工单确认粒度，例如研究、表号、组别、时点、亚组、统计量和指标。真正的重复测定要保留批次或重复号。区分均值、误差、区间端点、计数和百分比。编码为字符串的唯一行号用于定位，不能充当业务键掩盖重复。
3. 复制 rules.json，**换掉所有示例定义**。逐指标生成配置，不得沿用示例阈值。source 写键、单位和去重依据，ref 写指标规则定位。用工作区脚本生成映射及配置，避免无记录的手改。脚本拒绝遗漏列。标识之外有用的维度放 key，须一致才准合并的其他列放 compare，仅供溯源的列放 ignore。后两类仍在 audit.jsonl 的 raw 中。缺测标识不参与配对。
4. 若数据已是长表，以以下片段替换 wide，key **不含**指标列，程序自动追加指标；必须按实际表头调整。宽表每个度量列指定 metric 和独立的 unit 列或有明确依据的 fixed_unit。多列共用指标名会按同一业务键比较，需先拆出时点、统计量等维度。原表含多份文件时保留跨文件映射并在相同口径下合并后去重。

```json
{"long":{"metric":"metric","value":"value","unit":"unit"}}
```

5. 手头没有可用配置时先起草，再逐条确认：`python3 -B "$S/autoconf.py" SOURCE --dict DICT [--dict QC_RULES] --order WORKORDER --out ac01 --sample 200`。它按真实表头和可选字典生成 rules.draft.json、fields.json（每列 role、来源、置信度、证据）、needs_confirm.json 和 autoconf.json，并用 clean.validate 校验草案；校验不过就写 failure.json、退出码 3，不留非法配置。草案只用字典或数据能证明的东西：换算系数、上下界、token 数值一律不臆造，缺依据的项进 needs_confirm（例如某单位没有换算系数时，相应行会记为 unknown_unit，而不是被悄悄换算）。`--sample` 把前 N 行真实回放一遍，摘要写进 autoconf.json。草案必须逐条确认 needs_confirm 后才改名用于正式运行，示例 rules.json 的阈值不得沿用。`--dict` 可多文件重复传入（后文件覆盖同字段事实并合并 factors/missing）；字典 CSV 支持“一指标多行、每行一个单位/倍率/上下限”的 QC 表（列名如 `metric,target_unit,unit,factor,min,max,limits,missing,ref`，`missing` 支持 `ND:not_detected; -999:entry_missing` 或 JSON 对象），也支持 JSON（字段映射或列表）和 Markdown 表。`--order` 从工单读取显式 `key:` / `metrics:` / `ignore:` 行并写入 order_hints；未写明的角色仍按字典优先、表头语义、数据证据依次推断，并在 fields.json 记来源。

## 五类处理的决策顺序

1. **缺失和删失**。先按指标查 missing。支持 blank、entry_missing、source_missing、not_measured、not_detected、below_limit、above_limit、censored、invalid_source。同一个 ND 在不同字段可能有不同语义。空白默认 blank；真零与负零均作为数值。编码不明确则待核。仅工单明确比较符语义时启用 limits，保留原运算符和阈值、换算后阈值，不将阈值当测量值。若未检出明确代表左删失，映射到 below_limit 并保留原码。
2. **格式和单位**。键仅对 trim 中字段做 NFC 与去首尾空白，fold 仅用于可忽略大小写的标识，aliases 按列映射规范化后的精确文本，key_missing 按列列出缺失码。数值和单位去首尾空白并做 NFC，replacements 只修复有证据的表示字符，tokens 映射完整异常串。decimal 可为逗号或点。units 是从源单位到 target 的正乘数，因子和界限用十进制字符串。只允许量纲一致的换算。先记录原值和有效位，再计算，不提前舍入。未知单位不能默认等于目标单位。核对百分比与比例、每百与每千、样本量和分母。空单位只有明确依据才可映射。v5 额外接受且逐格记录：UTF-8 BOM/UTF-16 BOM/GBK 文本、零宽字符、全角数字标点、Unicode 负号、NBSP/窄空格/普通空格千分位（`4 300`）、科学计数法（`2.50E3`、`5.2 × 10^3`、`5.2×10³`）、数值内嵌单位（单元列空时 `5.2 mg/L`、`<500 µg/L`、`45 %`；无单位列而配置了 `fixed_unit` 目标默认时，单元格显式单位可按字典倍率覆盖默认；真实单位列与内嵌单位倍率不一致则记 `unit_conflict` 并 review，不静默取其一）、微符号 `µ` 与希腊 `μ` 双向、`mcg`/`ug`/`mg L-1`/`percent` 等有依据写法；数值哨兵如 `-999.0` 与字典 `-999` 等价，缺失码大小写/NFC 唯一匹配。`units` 中与 `target` 等价的拼写倍率必须为 1；含 `scale` 或其他修复步骤的保留值在 `audit.jsonl` 可逐项复核。内嵌单位必须能被字典 units 解析或单位形状明确；否则 `unknown_unit` review，不猜。
3. **异常**。先还原单位再应用 min/max 闭区间和 integer。硬违规隔离，保留候选和原因。warn_min/warn_max 仅触发 soft_warning，保留合理极值。仅当工单授权且同一指标、单位、统计量与组别可比时才做分布诊断，明确样本量和准则。分布可疑不自动删改或盖帽。按工单追加跨字段规则，例如下限≤上限、计数≤分母。违规时回到裁决表注明受影响字段、动作、理由，并同步重算最终报告。
4. **重复**。按键和指标分组，在单位统一后精确比较。duplicate 选 review 时整组隔离；equal_first 仅在所有候选有效等值且 compare 一致时保留第一条；valid_first 仅在工单允许优先取有效值时使用，保留第一条有效等值记录，无效成员仍待核。冲突组不得取均值或任意保留。若工单指定来源顺序、更新时间或整行去重，应先按依据稳定排序或按整行裁决，保留所有成员、选中者及未选理由。不要把不同源行擅自拼成一条完整记录。
5. **质量报告**。从最终表和事件表生成数字，逐字段给出输入分母、缺失分类及比率、删失、异常、未知单位、重复组数和成员、实际转换、保留零值、有效数、受影响 ID 及规则定位。解释排除或保留对可用分母的影响。标记可重叠，互斥去向才可相加。主观裁决附依据、候选解释、允许范围及不确定性。没有数据的比例留未定义。

## 调用和示例

本作品脚本和合成样例为原创，Python 3.9+ 标准库，无网络、安装或随机步骤。在本地将 S 指向本目录，正式任务把示例路径换为本次实际源文件及工作区配置，选新目录。

```sh
S=/skills/weekly-skill
python3 -B "$S/pipeline.py" run "$S/batch.json" batch01
python3 -B "$S/pipeline.py" check batch01
# 只需单表基础接口时可独立执行以下两步
cd /app/work
python3 "$S/clean.py" "$S/example.csv" "$S/rules.json" qc01
python3 "$S/verify.py" qc01
python3 -B "$S/report.py" qc01 qc01_report
```


示例字典以 sample、visit、指标为键，样品号忽略大小写，按等值首条去重。§x 规定 0 至 10 mg/L 有效，超过 8 标记，1 µg/L = 0.001 mg/L；ND 未检出、NM 未测、-999 源缺失。§n 为非负整数，ND 未测。示例预期为 14 行共 28 个度量，13 个可用、3 个重复、12 个待核。第 3 行 x 从 2.50E3 µg/L 转为 2.50 mg/L，第 4 行 x 的 <500 ug/L 仅保留 <0.500 mg/L 的界限。第 9、10 行 x 冲突而 n 等值。以上仅为接口示例。

## 输出及独立验收

- source.bin、rules.json、clean.py、verify.py 和 run.json 保存快照、哈希、版本、时间和复跑命令。仅在可信目录执行随附代码。重跑使用新目录，增量更新时按完整受影响键组重新裁决，跨版本按源坐标和业务键比较，勿按可变化的序号连接。
- all.csv 每个度量一行，qc_id 从 1 开始，review 和 duplicate 的 qc_value 为空。clean.csv 是有资格分析的子集。按 qc_metric、qc_unit 和真实分层键使用 qc_value，十进制字符串按精度要求解析。qc_state 描述源值，qc_action 决定是否纳入。不得将不同指标混合统计。
- changes.csv 列出原值、候选、最终值、单位、倍率、键变更、标记和去向；audit.jsonl 含全部原字段、逻辑记录号 record（不含表头）、物理行尾、列、阈值及重复关系。通过 qc_id 关联。候选值可能无效，不能用于统计。qc_unit 表示目标单位，未知源单位看 raw_unit。
- profile.csv 分指标和源字段统计；quality.json 含分组成员、规则来源和原列空白数。missing 包含空白、漏录、源缺失、未测和分类为未检出的记录，censored 独立。invalid 包括非法源码、格式不可解析和硬违规。unknown_unit 是单独标记。分母为去重前度量数。scale_candidates 与 scaled_kept 分别表示非一倍率候选和最终保留换算，单位同倍率改名另见 changed_unit_kept。
- verify.py 回读原字节与各表，以有理数复算保留值，检查来源覆盖、键唯一、去向、报告分子分母和逐文件复跑一致性。它不能证明规则解读正确，须独立抽查每种变换和所有冲突。空表与整列缺失分开报告。坏编码、缺列、配置错误、权限错误等保存实际命令、退出码和错误位置，缺材料、未决和执行失败分开写。
- report.py 只读 qc 目录并在独立目录生成：quality_report.md（来源、分母、缺失/删失/无效、逐字段与逐指标问题清单、重复组、转换计数、受影响 qc_id、异常与限制）、quality_summary.json（同数字机器可读 + 9 项一致性检查 + 输入哈希）、cleaned_wide.csv（保留全部原记录行，宽表列还原源列顺序，非 keep 格为空，单位列填目标单位）、cleaned_long.csv（仅 keep 格的 key+metric+value+unit）、row_decisions.csv（逐记录 keep/duplicate/review 计数与 clean/partial/excluded 去向）。报告数字直接来自 quality.json 与 audit.jsonl，重跑逐字节一致；输出目录不得等于 qc 目录。

**七类边界速查**（机器可读：quality.json 的 status 与 anomalies，失败时 failure.json 的 kind；clean.py 退出码 0 产出、3 为结构化失败，失败目录同样落盘。verify.py / pipeline.py 失败时同样在工作目录写 failure.json 与 FAILED.txt 并退出 3，先读 kind 与 hint 再决定下一步，不要原样重试）：

| 情形 | 识别 | 处置 | 写入 |
|---|---|---|---|
| 空表 | 只有表头、0 条记录 | 照常产出空表，比率留 null，不当错误也不做推断 | status=empty, anomalies=[empty_input] |
| 全列缺失 | 某源列 blank 数等于记录数 | 不删列，缺失率记 1.0，不拿该列改口径 | anomalies=[all_missing:列] |
| 编码乱码 | 形如 Âµg/mL 的 mojibake、全角数字、NBSP 或细空格、千分位、en/em dash 负号 | 只逆转有证据的字符并记步骤，无依据不猜 | audit.steps, anomalies=[encoding_repaired:n] |
| 单位不明 | 源单位不在 units 映射 | 不默认等于目标单位，保留 raw_unit 并 review | flags.unknown_unit, anomalies=[unknown_unit:指标] |
| 主键冲突 | 同键同指标出现不等值 | 不私自取值，整组 review 记成员与原因 | flags.key_conflict, anomalies=[key_conflict:指标] |
| 文件损坏 | 解码失败、含 NUL 或替换符、ragged 列数不齐 | 不静默当空集，退出码 3，行列定位 | kind=corrupt_file |
| 权限不足 | PermissionError | 不静默当空集，退出码 3，报路径与错误 | kind=permission_denied |

主路径只需要上面的清洗与回读验收。跨表对齐、审计图、可逆自证、无配置起草都是**按需**能力，任务要求时才用，参数见下一节。

## 交付前最后一次回读

工具产生中间表，不能替代实际工单。若要求原行数或宽表，按 record 和 field 从 all.csv 及原字段回填，遵守指定空值和标记，不能只导出有效子集。若目标是 SQL、复合单位、日期时区、数值与单位混排、非线性换算、整行选择或复杂 QC，在工作区写专用适配及逆向检查，保留来源坐标与转换差异。记录实际表名、查询与返回行数；日期按明确时区转换，歧义待核。超内存数据按完整业务键分区。任务不适用于统计建模、推断个体数据或恢复不可识别的源值。

把所需最终表、适配脚本、规则、可复跑代码、日志、证据和质量报告保存到 /app/output，遵守原件复制限制。生成 result.json，逐项填入原 case_id 和 output_contract 全部字段及正确类型，不自创替代结构。记录状态、来源、未决项、受影响范围与限制，封闭结构将补充信息放入允许的附件。若要求图表，按口径选择缺失率条形图或同量纲点图，注明分母，按要求附可编辑文件和真实渲染预览。

**从最终交付文件重新计算**每列有效数、空值数、异常数、重复组及转换数，核对原度量数 = 有效 + 冗余 + 待核，检查漏行、重复键、单位和未授权修改。适配后不得沿用失效的中间数字。验证 JSON 无非有限数、文件名大小写和相对路径正确，逐条核对每项工单有结果或明确失败原因。

## 按需工具索引（任务要求时才用）

**跨表主键对齐**：两张表要按主键对齐（例如样品表 + 分组表）时用 align.py：`python3 -B "$S/align.py" spec.json out01`，spec 写 source、left、right（相对 spec 的路径）、on（键列）、how（left 或 inner）、trim、fold、dup_right（error 或 first）。产出 joined.csv 与 align.json：左右行数与唯一键数、重复键行数、matched_left_rows、unmatched_left/right（规范化后的键）、cardinality（one_to_one / many_to_one / one_to_many / many_to_many）、左右重名列加 _left/_right 后缀并记进 columns.renamed。右表键重复且 dup_right=error 时直接拒绝不落目录；how=left 时未匹配左行保留、右列留空。

**审计图（要求图表时）**：chart.py 生成审计图：`python3 chart.py quality.json all.csv charts` → missing_rate.svg（每个指标/字段一条，分母取 quality.json 的 missing.denominator，宽表里与指标重复的字段条已去重）、bounds.svg（只画 qc_action=keep 且已换算到目标单位的值，红=min/max，琥珀=warn）、chart.json（选型理由、分母与输入哈希）。图为可编辑 SVG，不依赖绘图库，重复运行逐字节一致。

**可逆自证（要求证明转换无信息损失时）**：revert.py 做可逆自证：`python3 revert.py qc01 原文件.csv [--encoding utf-8-sig] [--delimiter ,] [--out revert.json]`（不传编码/分隔符时自动读取 qc01/rules.json，支持 UTF-16/GBK）→ 由 audit.jsonl 的 raw 原文（解码后、任何规范化之前）按记录号重建源表，与给定源文件逐格比对。一致时打印 `REVERT OK n rows / m columns identical to source` 并退出 0；有差异打印首处差异（`first=record:field source=… audit=…`）并退出 1。它证明单位换算、全角/乱码修复、空白规范化没有丢信息；源文件被改一格也能被抓出。

**随包数据字典模板**：`dictionary.template.csv` 列出 field / role / unit / target / factors / missing / min / max / warn_max / integer / ref 十一列，可直接改成真实字典喂给 autoconf 的 `--dict`；也支持 JSON 与 markdown 表，列名认中英文别名。若组织方给的是逐指标 QC 规则表，可用 `metric,target_unit,unit,factor,min,max,warn_min,warn_max,limits,integer,decimal,missing,ref` 列，每个 metric 可占多行（每行一个源单位及其 factor），`autoconf.py` 会合并同一 metric 的 factors/missing 并优先使用 target_unit。模板里的阈值只是示例，必须换成工单实际值。

**无现成配置时起草草案**：`python3 -B "$S/autoconf.py" 源文件.csv --out ac01 --sample 200`，产出 rules.draft.json / fields.json / needs_confirm.json / autoconf.json；草案先给人确认换算系数与上下界，再交给 clean.py 正式跑。
