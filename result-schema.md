# result.json schema 与 output_contract 对齐

`result.json` 只能由 `scripts/build_result.py` 生成。唯一真源是 `/app/work/facts.json`，不在 Markdown 与 JSON 中分别维护事实。

## 1. 统一位置规则

1. 顶层始终有 `case_id` 和 Harbor 诚实信封 `status/sources/uncertainty/change_records`。
2. `output_contract` 声明的字段全部放顶层，名称与类型按契约。
3. **Skill 状态位置只有一个定义**：顶层 `status` 是当前状态，`_skill.status` 是其完全相同的规范镜像；即使契约也声明 `status`，二者仍必须相同。validate 对不一致直接报错。
4. 其他字段若与契约重名，顶层由契约适配器占用，Skill 标准值保存在 `_skill.<field>`，不覆盖契约。`_skill.main_result/six_elements_coverage/limitations/run_checks` 始终存在。
5. 未提供 output_contract 时使用默认字段，并在 limitations 说明实际边界。

这一规则同时适用于 SKILL 和本文件，不再有“status 只放顶层”与“契约有时移入 _skill”的双布局。

## 2. 默认结构

```json
{
  "case_id":"string",
  "status":"success | partial | cannot_determine | refuse",
  "main_result":{"chapter":"methods_experiments.md","followup_questions":"followup_questions.md"},
  "six_elements_coverage":{
    "steps":{"covered":true,"evidence_count":1,"evidence_ids":["S001"],"notes":""},
    "setup":{},"parameters":{},"dataset":{},"comparison":{},"reproducibility":{}
  },
  "sources":[{"file":"string","location":"#L1","quote":"string","used_for":"element:id"}],
  "uncertainty":[{"item":"string","status":"uncertain | conflict | missing","detail":"string","action":"string"}],
  "change_records":[{"from":"string","to":"string","reason":"string","evidence":"string"}],
  "limitations":"string",
  "evidence_count":1,
  "run_checks":{"check_version":"0.3.0","evidence_records_checked":1,"anchors_checked":1,"anchor_verification":"not_run","anchors_content_verified":0},
  "_skill":{
    "schema_version":"0.3.0",
    "status":"与顶层相同",
    "main_result":"规范文件映射",
    "six_elements_coverage":"规范覆盖对象",
    "authoring_mode":"draft-only | draft+evidence | evidence-only",
    "delivery_profile":"standard | compact",
    "source_of_truth":"facts.json",
    "limitations":"string",
    "run_checks":"与顶层 run_checks 相同"
  }
}
```

标准模式的 main_result 还包含 parameter_table/reproducibility_checklist/extraction_evidence；compact 只列实际存在的文件。所有路径为相对 `/app/output` 的安全相对路径。

## 3. evidence_count / run_checks 由脚本计算

每个要素的计数是该 element 下具有来源且非 missing 的唯一 evidence ID 数；`evidence_ids` 与计数同步输出，顶层 `evidence_count` 是六要素之和。coverage_notes 和 facts 顶层禁止手填这些计数。validate 传入 facts 时重新计算并比较，同时检查每个计数等于 evidence_ids 长度。

`run_checks` 是 build 实测生成的对象，至少记录 `check_version=0.3.0`、结构化真源/契约类型/单源渲染/计算状态策略，以及契约字段、证据记录、锚点、冲突、同文档冲突、数值/文本归一化、派生参数、正文令牌和量纲检查的计数。`anchor_verification=passed` 仅在传入 `--materials` 且全部证据锚点通过位置与逐字引文核实时使用，此时 `anchors_content_verified=anchors_checked`；未传材料为 `not_run` 且内容核实计数为 0。`unmapped_units/unmapped_unit_records` 列出未换算单位及记录 ID，`narrative_duplicate_literals` 只能为 0。顶层与 `_skill.run_checks` 必须完全一致；facts 手填该字段会报错。它只表示这些确定性检查实际执行，不表示科学内容全面正确。

`sources` 只保留每要素最多 5 条关键锚点，冲突双方优先。完整证据在标准模式证据表；compact 不为了“看起来完整”复制大数组。

## 4. conflict 的机器可读结构

```json
{
  "item":"dropout",
  "evidence_id":"P_DROPOUT",
  "status":"conflict",
  "scope_key":"phase=finetune;subset=train",
  "value_a":"0.5",
  "source_a":{"file":"config.yaml","location":"#L7","quote":"dropout: 0.5"},
  "value_b":"0.4",
  "source_b":{"file":"train.log","location":"#L99","quote":"dropout=0.4"},
  "resolution":"unresolved_author_confirmation_required",
  "conflict_kind":"cross_document",
  "detail":"见来源锚点与追问清单",
  "action":"补充真实材料或由作者确认"
}
```

`value_a/source_a/value_b/source_b/resolution` 为强制字段；有单位时同时保留 `unit_a/unit_b`，compact 同样如此。同文档冲突标 `same_document`。不允许只给 options 而丢失五个一等字段，也不允许以来源优先级填充 resolution。

## 5. 契约字段适配

支持两种常见声明：

```json
{"sections":{"type":"object"},"parameters":{"type":"array"}}
```

或 JSON Schema 风格（未列 `required` 的 properties 默认可选；无 `type` 的自定义必填字段不限定 JSON 类型）：

```json
{"type":"object","required":["sections"],"properties":{"sections":{"type":"object"}}}
```

内置适配器：

| 契约字段 | 生成值 |
|---|---|
| `chapter` / `methods_experiments` | 章节相对路径 |
| `sections` | 由 narrative 渲染的 section key→正文对象 |
| `parameters` | 从参数 evidence 生成的对象数组 |
| `parameter_table` / `reproducibility_checklist` | 对应相对路径；在 draft-only 中会强制标准交付 |
| `reproducibility` | 领域裁剪后的清单数组 |
| `followup_questions` | 追问对象数组 |
| `extraction_evidence` | 标准模式的证据对象数组 |
| `files` / `main_result` | 实际文件映射 |
| `status/sources/uncertainty/change_records/limitations` | 诚实信封 |
| `six_elements_coverage/evidence_count/run_checks/authoring_mode` | 脚本计算的覆盖、计数、运行检查与模式字段 |

无内置适配器的自定义必填字段必须来自 `contract_values.<field>`，不得由模型在 result 里另写。契约明确要求的 sections/parameters 会产生必要的另一种表示，但它们与 Markdown 同源；契约未要求时不添加整章/整表可选副本，控制重复膨胀。

## 6. 文件集合与校验

- 标准模式严格六文件：result、章节、参数表、复现清单、追问、证据表。
- draft-only compact 默认三文件：result、章节、追问；显式契约需要附件（包括 `extraction_evidence_file`）时升级标准六文件。compact 不输出复现附件，但 `uncertainty` 仍保留复现缺口，追问清单保留其中 P1/P2 项；冲突正文指向实际存在的 `result.uncertainty` 与追问清单。
- validate 校验 JSON、契约字段和类型、四态、冲突五字段、来源锚点格式、数值占位误用、main_result 路径、status/run_checks 镜像、脚本计数和文件集合。契约必填的 `parameters/reproducibility/extraction_evidence` 数组不得为空；JSON Schema 可选字段允许合法空数组。
- JSON Schema `required` 中即使出现未在 `properties` 声明的字段，也必须由内置适配器或 `contract_values` 供值，不能静默遗漏。`main_result` 必须是非空对象，且与 `_skill.main_result` 完全一致；所有契约文件路径必须指向实际存在的安全相对文件。
- 带 `--facts` 时重算 evidence_count/run_checks 并逐字比较全部生成物；再带 `--materials` 时核实全部证据锚点内容。build 与 validate 必须采用相同 materials 选项。
- 不带 facts 只是有限的 result-only 检查，终端必须写“anchor content NOT verified / facts rebuild NOT run”；带 facts 不带 materials 也必须写“anchor content NOT verified”，不得笼统宣称锚点通过。

## 7. status 与局限

- success：六要素均有支撑，无未处置冲突、uncertainty 或复现缺口；只能由脚本计算，facts 禁止填写 `status`。
- partial：有可用成稿，但存在已标注的 uncertain/conflict/missing、未覆盖要素或复现缺口。
- cannot_determine：核心材料全部不可读，无法形成可用成稿。
- refuse：超范围或要求伪造，由上层流程拒绝，不通过 facts 硬写。

validate 即使不带 facts，也会拒绝 success 与非空 uncertainty、未覆盖六要素或结果中可见的复现缺口并存；带 facts 时还会通过同源重建发现任何状态篡改。部分完成必须写具体局限。所有结果都应保留脚本边界：不能识别所有科学错误，不证明实验实际执行，不能把抽样日志说成全文检查。未传 materials 时，局限必须明确锚点内容未核实。
