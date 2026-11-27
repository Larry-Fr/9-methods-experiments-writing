# 参数表与三方对齐规则

`parameter_table.md` 由 `scripts/build_result.py` 从 facts 的 `element=parameters` 记录生成。不要手写或二次复制到 result；契约要求 `parameters` 数组时，脚本也从相同记录生成。

## 1. 渲染列

| ID | 参数名称 | 原文取值 | 单位 | scope_key | 归一化取值 | 来源锚点 | 状态 | evidence_class |
|---|---|---|---|---|---|---|---|---|

- **原文取值**：保留 raw value；冲突分别显示 A/B 的值与单位，不选边；missing 为待确认占位。
- **scope_key**：区分预训练/微调/推理、train/val/test、实验阶段与对象。
- **归一化取值**：脚本计算，支持科学计数法、文本归一和已定义单位换算；不覆盖原文。区间标“区间”并保留上下限与单位，文本值不以空列冒充无数值。
- **来源**：真实 file + #location + ≤80字 quote；带 `--materials` 时逐字核实内容。
- **状态**：confirmed/uncertain/conflict/missing 四态。
- **evidence_class**：executed/reported/intended/inferred/derived；与状态正交。

## 2. 冲突行

```text
原文取值：A：value_a + unit_a；B：value_b + unit_b
归一化取值：A：normalized_value_a + normalized_unit_a；B：normalized_value_b + normalized_unit_b
正文（标准）：【待确认：参数名；来源冲突，双方取值见参数表 ID】
正文（compact）：【待确认：参数名；来源冲突，双方取值见 result.uncertainty 与追问清单 ID】
```

结构化记录必须同时含：

```text
value_a / source_a / value_b / source_b / resolution
resolution = unresolved_author_confirmation_required
```

同一文档内部矛盾也采用该结构，并由脚本标 `conflict_kind=same_document`。配置/日志冲突不因来源优先级而选边。归一化后等价的写法差异不是冲突，例如 1e-3 与 0.001、`100 μm` 与 `100 µm`；不同 scope 的合法差异也不是冲突。正文数字统一千分位和十进制/科学计数法显示，`%` 前不留空格；常见 patients/images/databases/sequences/steps 等量词本地化，若 narrative 已写中文量词则不重复添加。

## 3. 三方审计

| 记录类型 | 审计规则 |
|---|---|
| confirmed / uncertain | 正文、参数表、契约参数数组均由同一 JSON 记录渲染，值和单位一致 |
| conflict | 只做可回链审计：A/B 各自有非空锚点、resolution 未解决；**不要求 A=B** |
| missing | 无来源值，正文为占位，进追问与 uncertainty |

`validate.py --facts ...` 重新渲染并逐字比较所有产物；任何手改 Markdown/JSON 都视为漂移。它不会像脆弱的文本数字扫描那样把章节编号、冲突双方或不同 scope 错判为不一致。

## 4. 派生值与批量示例

派生记录保留原式，并给 `derived_from` 锚点与 `derivation`：

- 10 mg/ml ÷ 1000：value=0.01 mg/ml，normalized_value=10 μg/ml。
- 12/GPU × 1 GPU：multiply(12,1)=12；原文仍保留。
- 梯度累积、多 GPU 总 batch 等没有明确材料时不得推断。
- 若同时存在字面 `value` 与 derivation，二者不一致直接报错；脚本不静默覆盖字面值。

脚本只做有限、确定性的数值/文本/单位归一化，不证明公式、实验设计或科学结论正确。
