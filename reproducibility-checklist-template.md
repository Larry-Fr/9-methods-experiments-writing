# 领域裁剪复现清单

最终清单由 build 根据 facts 的 `domain` 和 `reproducibility` 生成。只展开核心项和选中的领域包，不把其他领域项目全部写成 N/A。

## 1. 输入方式

```json
{
  "domain":"wet_lab",
  "reproducibility":{
    "reagents":{"status":"provided","detail":"厂家/货号见 reagents.md#L4-L9；批号缺失"},
    "instruments":{"status":"uncertain","detail":"有型号，校准日期待确认"},
    "biomaterial":{"status":"missing","detail":"未提供 STR 与支原体检测"}
  }
}
```

`status` 支持 `provided/missing/uncertain/not_applicable`（或已给/缺口/待确认/不适用）。detail 必须写真来源、真实缺口或不适用理由；`provided` 不得省略 detail 或仅写“未提供”，`not_applicable` 不得以“未提供/N/A/不适用”代替具体理由。不适用项不产生追问且不计入缺口。domain 可为字符串或数组：`ml/wet_lab/clinical_behavior/materials_chemistry/generic`。

## 2. 核心项与顺序

领域包前置，其后加入通用核心项；多领域按 key 去重。

- materials：对象来源、版本或批次。
- preprocessing：预处理/前处理步骤与条件。
- outputs：原始记录、产物和输出路径。
- limitations：具体适用范围与失效场景。
- repeats：独立重复、技术重复/生物学重复及统计方式，仅作为 `wet_lab` 与 `materials_chemistry` 的核心项；ML 和临床/二次研究不机械追加。

## 3. 领域扩展包

### `ml`

code_commit、entrypoints、runtime、CUDA/驱动/精度、硬件、seed、determinism、数据获取与划分种子、train/eval command、checkpoint。配置存在但没有命令时可重建，必须标“由配置重建，未经命令验证”；入口脚本未知不得臆造。

### `wet_lab`

- 细胞株/菌株来源、鉴定与支原体检测。
- 试剂厂家、货号、批号、纯度与工作浓度。
- 仪器型号、关键设置与校准。
- 时间、温度、转速/相对离心力及判断条件。
- 伦理、生物安全与废弃物处置（如适用）。
- 阴性/阳性/空白对照。

不会输出无关的 CUDA、commit、seed 项。

### `clinical_behavior`

注册号与方案、伦理批号与知情同意、随机化实现与分配隐藏、盲法、样本量依据、缺失数据/排除标准、结局与分析人群。

### `materials_chemistry`

原料批号与纯度、合成条件、表征仪器与校准、原始谱图/曲线、拟合模型/初值/约束、公式原文与量纲核对。

多领域研究可用 domain 数组，脚本按 key 去重，而不是机械拼接重复项。

## 4. 缺口与追问

复现缺口自动进入 followup_questions；P1 为阻断复现，P2 为影响可比性，P3 为次要输出/硬件细节。`not_applicable` 渲染为“不适用”，不追问、不计缺口；清单末尾分别汇总已给、缺口、待确认和不适用数量。draft-only compact 不生成大面积复现占位表，追问清单保留 P1/P2 高价值缺口，`result.uncertainty` 保留全部缺口；这不表示复现材料齐全。若契约要求 `reproducibility` 数组，compact 自动升级为标准交付，禁止返回空数组冒充已履约。

只有名称没有版本不能写已给；来源没有单位不能编单位；缺种子/批号/伦理等按所选领域追问，不把计算类规则强加给湿实验或临床研究。
