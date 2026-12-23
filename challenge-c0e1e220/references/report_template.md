# 统计结果报告模板

把 `analysis.json` 的数字填进来即可。**每个结论都必须绑定效应量与区间**；没有区间的方向性表述一律不写。
尖括号项换成实际值；不适用的段落整段删掉，不要留空壳。

---

## 1 数据与口径

- 来源：`<文件名 / 表名>`，SHA-256 `<analysis.json 或 audit.json 记录的哈希>`
- 字段：id=`<列名>`，分组=`<列名>`，终点=`<列名>`，单位=`<已统一的量纲>`
- 清洗：输入 `<n_input>` 行 → 纳入 `<actions.include>` 行；缺失 `<actions.missing>`、无效 `<actions.invalid>`、重复 `<actions.duplicate>`、冲突 `<actions.conflict>`
- 去重口径：`<review / equal_first，以及工单依据>`
- 缺失码：`<plan.missing 列表及其语义>`

## 2 描述统计

| 组 | n | 均值 | 标准差 | 中位数 | IQR |
|---|---|---|---|---|---|
| `<组名>` | `<n>` | `<mean>` | `<sd>` | `<median>` | `<q1–q3>` |

## 3 方法与依据

- 设计：`<paired / independent / association / contingency>`；依据：`<auto.design.why 或工单原文>`
- 检验：`<primary>`；依据：`<auto.method.why：正态性判定、样本量、方差情况>`
- 无法从文件验证的假设：`<auto.method.unverifiable 逐条>`
- 多重比较校正：`<multiplicity.correction，未做则写"单一比较，未校正">`

## 4 推断结果（结论与区间绑定）

| 比较 | 差值 / 效应量 | 置信区间 | 统计量 | df | p | p_adjusted |
|---|---|---|---|---|---|---|
| `<A − B>` | `<difference / rank_biserial / r>` | `<ci_low, ci_high>` | `<t / U / W>` | `<df>` | `<p>` | `<有则填>` |

**结论句写法**：在 `<单位>` 口径下，`<A>` 相对 `<B>` 的差值为 `<点估计>`（`<1−alpha>` CI `<下界>`～`<上界>`，`<检验名>` p=`<p>`）。
区间跨 0 时写"未检出差异"，不写"等效"；秩检验写"分布位置差异"，不写"中位数差"。

## 5 边界与未决

- 样本量 / 方差 / 缺失比例的限制：`<例如某臂 n<2、常数臂、缺失比例过高>`
- 口径不明需确认的问题：逐条抄 `auto.questions` 的 `question` 与 `evidence`
- 本次不能推出的结论：`<越界推断清单>`

## 6 复跑

```sh
python3 analyze.py <源文件> <plan.json> <新目录>
```

- 生效配置：`<plan_resolved.json（用了 auto 时）/ plan.json>`
- 环境：Python `<版本>`、NumPy `<版本>`、SciPy `<版本>`
- 中间件：`audit.json`（逐行去向）、`fields.json`（列与来源）、`included.csv`（纳入统计的行）
- 本计算器无随机过程；`seed` 仅作记录。

---

**填写检查**：① 每个 p 都配了效应量与区间；② 单位与有效数字与原表一致；③ 分母写清是去重前还是去重后；
④ 未验证的假设没有被写成已验证；⑤ 报告里的每个数字都能在 `analysis.json` 里指到出处。