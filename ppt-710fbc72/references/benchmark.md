# 本地对照基准：academic-template-transfer v3（0 次模型调用）

本基准只验证本地真实文件、真实继承关系与真实导出，不代表平台正式案例分数。所有样本均为自造合成模板、论文片段与起始稿，不能冒充平台材料。

## 运行方式

```sh
python3 -B scripts/bench.py --out /tmp/old_bench       # 旧版 10 项机械检查
python3 -B scripts/bench_v3.py --out /tmp/v3_bench      # 旧版回归 + v3 新场景 + 负向探针
# 可选历史对照（v2 包目录只用于本地能力缺口探针，不是复现必需）
python3 -B scripts/bench_v3.py --out /tmp/v3_bench_ab --v2 <v2-skill-dir>
```

渲染为 LibreOffice 7.3.7.2 真实导出 PDF/PNG；解析用 PyMuPDF 2.1；PPTX 用 python-pptx 1.0.2。环境：Linux 云主机、Python 3.12.11。`assets/bench_report.json` 保存 2026-12-26 一次完整运行的原始输出。

## 旧版回归（10 项机械检查）

条件 A 为基线模拟：python-pptx 向模板加页、只填标题，不绑定证据、不做继承审计/渲染复核。条件 B 为本 Skill 全流程。

| 样本 | 基线 | 本 Skill | 用时 |
|---|---|---|---|
| create 单页（claim=证据、三要素备注、复核表、PDF） | 2/10 | **10/10** | 10.3 s |
| create 双页（measured 锁 8 ms、result、exact=2） | 2/10 | **9/9** | 10.3 s |
| edit 模式（跨稿继承、routes、before 文本/备注） | 0/9 | **9/9** | 10.5 s |
| 6 项负向探针（引文缺失/不支持锁值/未锁数字/字号过小/备注照抄/claim 不可见） | — | **6/6 拦截** | — |

适用项合计：基线 4/19，本 Skill **28/28**。基线只偶然保留标题与占位符位置。

## v3 新能力场景（30 项检查）

| 场景 | 检查点 | 结果 |
|---|---|---|
| S1 新建：多段落 + 自由文本框 + 合同 | build/verify、自由框审计（binding=free、fallback_reason）、真实渲染、review、export+contract | **5/5** |
| S2 新建：PDF 原图裁取 + 图注 + 视觉核对 | build/verify、图片占位符绑定、PDF 图区域视觉匹配、review、export+contract | **5/5** |
| S3 起始稿迁移到目标模板（文本+图片+讲稿+路由） | migrate 草稿无 unresolved、build/verify、routes 覆盖所有原对象、渲染、review、export+contract | **6/6** |
| S4 原位多段落改稿 | build/verify、未命中对象 XML 原样保留、渲染、review、export+contract | **5/5** |
| S5 论文 PDF → 模板草稿（含图注候选与裁图） | scaffold 生成≥3 页且图已附着、build/verify、渲染、review、export+contract | **6/6** |
| S6 未知 case.json 扫描 | template/start/docs 识别、audience/seconds/limit/min_pt 识别、缺失路径报告与 migrate 推荐 | **3/3** |

合计：**30/30**。完整 v3 运行（含旧版回归 3 次 LibreOffice 导出、5 个新场景导出与负向探针）耗时 **98.6 s**。

## v3 负向探针（10 项，全部应拦截）

`free_box_without_reason`、`duplicate_target_slot`、`unlocked_number`、`notes_copied_from_slide`、`picture_not_in_picture_placeholder`、`picture_crop_outside_page`、`start_route_missing`、`start_hash_mismatch`、`contract_missing_field`、`tamper_after_build`：**10/10 按预期失败**（退出码非 0 且错误定位符合预期）。

## v2 能力缺口探针（可选，本地历史包）

用 v2 工作副本运行 S1 的 v3 plan：`deck.py` 在 preflight 因缺少多段落/自由框支持而报错退出（rc=1）；v2 包无 `migrate.py`、`scaffold.py`、`contract.py`，`deck.py` 无 `start_page` 起始稿图片绑定。该探针仅记录本地旧包能力边界，不代表 v2 平台分数，也不参与默认复现。

## 边界

- 所有样本为合成材料，与平台固定案例无关；不声称任何隐藏测试或平台分数。
- 机械检查通过只证明结构、证据绑定、版式继承、PDF 文本/区域和合同字段一致；科学解释正确性、审美与受众适配仍需人工查看 PNG/PDF。
- 基线是“只填标题”的机械模拟，不代表平台基础 Agent 的真实输出；公平平台对照由平台生成。
- 字体替换、稀疏线稿和 PDF 分块可能使视觉阈值报警或漏报，需看原尺寸 PNG。
