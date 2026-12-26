# 异常处理矩阵

原则：错误不静默吞掉。`flow.py` 写 `status.json`（failed + stage + error）与
`events.jsonl`，然后非零退出；修正后**换新 run 目录**重跑（`lock.json` 会拒绝在
修改输入/计划/代码后复用旧目录）。`batch.py` 把单端点失败隔离到 `batch.json`，其余
端点继续；`verify.py` 任何不一致都抛错，不自动放宽容差。

| 情况 | 触发/表现 | 处置与恢复 |
|---|---|---|
| CSV/SQLite 空表、空文件、重复表头、列数为 0 | `read()` 抛 `empty or repeated headers / empty table`（stage=read） | 核对挂载路径与表名；不要用空占位文件跑统计，`result.json` 标 partial 并写明缺失 |
| CSV 行列数不一致（ragged） | `ragged records`（stage=read） | 检查引号内换行/分隔符；指定 `delimiter`，或先用脚本另存规范副本并保留原文件 |
| 字段名缺失/拼错 | `mapping error [...]`（stage=clean） | 对照 `PRAGMA table_info` / CSV 表头精确修正 `fields`；大小写敏感 |
| 数值类型不符（`#ERR`、`bad`） | 该行打 `invalid`，在 `steps.json` 的 invalid 步排除，`audit.json` 保留原值；不中止 | 查明是否缺失标记或单位混入；若是字典定义缺失词则补进 `missing`，否则在报告中报告剔除了几行及原因 |
| 缺失/删失标记 | `missing` / `censored` 分别打标，从不填零；不得把数字 0 写成缺失 | 标记区分大小写并与数据字典完全一致；`missing` 必含 `""` |
| 键冲突 / 同键同值重复 | 同 id 不同值 → 整组打 `conflict` 全隔离；同键同值 → 保留首条、其余 `duplicate` | 查源是否重复录入；若重复测量有独立含义，必须改用复合键并另建规范表（记录转换与行数影响） |
| 越界值 | 超出 `bounds` 闭区间 → `outside`，按步骤排除并记回查 | 确认边界来自数据字典；合法的高值/负值应修改 `bounds` 并更新 `basis`，不能静默保留或删除 |
| 全部行被排除 | `analyze()` 抛 `no eligible records; review audit`（stage=statistics） | 读 `steps.json` 看每步流失与 `audit.json` 逐行原因；不能报均值 0 |
| 单样本组 / 零方差 | 统计保留 `sd=None`/`0`，组标 `small_n`；Welch 抛 `insufficient n or constant group` | 只做描述并说明不可推断；不要伪造显著性 |
| `welch=true` 但未证明独立性 | 抛 `document design and mean-model justification` | 设计不支持独立性时设 `welch=false`，只报告描述统计与效应大小 |
| 扫描/编码错误 | `UnicodeDecodeError`；仅当 BOM 为 UTF-16 时自动回退，否则报错 | 明确设置 `encoding`（如 `gb18030`、`utf-16`）或用脚本转存副本；禁止静默忽略坏字节 |
| 数值格式错误 | 全角数字、Unicode 负号、逗号小数会先归一；仍不匹配正则 → `invalid` | 检查是否混入单位/千分位；不要用 `float` 失败就整行静默丢弃（那是基线做法） |
| SQLite 存在 `-wal` | `export a consistent, closed SQLite snapshot first` | 先 checkpoint/导出关闭的一致性快照，不直接读运行中的库 |
| SQLite 表/视图不存在 | 报错并列出可用表/视图 | 核对 `sqlite_master`；注意视图也可用 `table` 指定 |
| SQL 写语句/多语句/注释 | 抛 `sql must be one read-only SELECT/WITH statement without comments or semicolons` | 改为单条只读 SELECT；连接本身 `mode=ro` + `query_only=ON` |
| 数据库连接/权限失败 | `sqlite3.OperationalError` 等（stage=read） | 检查路径、只读权限与文件是否被占用；不能连接时如实报错，不伪造结果 |
| 字体缺字形（中文组名/单位） | `set font with full label coverage` / `missing field glyph` | 在 plan 里设 `font` 为已安装且有覆盖的字体，或保存双语短名映射（不猜字形） |
| 分组 >40 | `split high-cardinality panel; retain full statistics` | 分面或输出完整统计表并在报告说明分面方案，不能截取前几组冒充全部 |
| 标签过长导致 x 轴绘图区过窄 | `shorten labels or split panels` | 缩短组名/改用缩写映射并在报告保留原名 |
| 缺少 SciPy | Welch 阶段 `No module named scipy`；`diagnose.py` 记 `unavailable` | 安装 SciPy 或保留描述统计 + 明确说明未做 Welch/推断；诊断 JSON 中 `shapiro_p/levene_p` 为 null 并带 note |
| 输出被改动/不一致 | `verify.py` 抛行数、映射、统计、报告、SVG 几何或哈希错误 | 不手改证据；修代码或计划后在新目录重跑；容差固定（均值 1e-10、SD 1e-9、绝对 1e-12、几何 0.001） |
| 输入/计划/代码已变但复用旧目录 | `changed input/code; choose new directory` | 换 `run2` 等新目录；保留旧目录用于版本对比 |
| 目标目录非空 | `choose empty run directory` | 清空/换新目录（仅 `events.jsonl` 可存在） |
| 批量中一个端点列名缺失等 | `batch.json` 中该端点 `status=failed, stage=flow, error=...`；其他端点继续；`batch.py` 返回 1 | 修正该端点 y/配置后重跑；`--verify` 只对 verified 端点复核并核对统计一致 |
| 相关列全为常数或 n<3 | 该对 `pearson_r=null`、CI=null，报告显示 n/a，不编造 | 说明该列无变异/样本不足；不要删掉该对或填 0 |
| 草稿角色/占位单位未确认 | `autoplan.json.needs_confirm` 列出猜测 group/id、`REPLACE_ME_UNIT`、开区间等；`REPLACE_ME` 单位会被 `flow.py` 直接拒绝 | 读 `task.md`/数据字典后修正 `plan.draft.json` 再运行，不得直接交付占位值 |
| 运行超时/预算不足 | 分批端点（`--jobs` 并行）或先交付已验证的主端点 + partial 说明 | 预留最后阶段做 contract 检查与证据复制；不虚报完成 |