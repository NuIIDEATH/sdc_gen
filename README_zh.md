<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/hero.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/hero.svg">
    <img src="./assets/readme/zh/hero.svg" width="100%" alt="soc_sdc v2.0：一份规范编译输出 Synopsys、Cadence 与 Vivado 三套零运行时 Tcl 签核约束。">
  </picture>
</p>

<p align="center">
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Version-v2.0.0-0F766E?style=flat-square" alt="Version v2.0.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2563EB?style=flat-square" alt="License MIT"></a>
  <a href="#快速开始"><img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square" alt="Python 3.10+"></a>
  <a href="#工作原理"><img src="https://img.shields.io/badge/SDC-3%20dialects-B45309?style=flat-square" alt="SDC for Synopsys, Cadence and Vivado"></a>
  <a href="#工作原理"><img src="https://img.shields.io/badge/Runtime%20Tcl-zero-047857?style=flat-square" alt="Runtime Tcl zero"></a>
  <a href="#工作原理"><img src="https://img.shields.io/badge/Spec-Excel%20%E2%87%84%20YAML-6D28D9?style=flat-square" alt="Spec Excel ⇄ YAML"></a>
</p>

**soc_sdc** 是 SoC 时序约束编译器。它结合时钟、引脚和层次信息，将 Excel 或 YAML 规范编译成适用于 Synopsys、Cadence 和 Vivado 的静态 SDC，并给出加载顺序和审查报告。大语言模型（LLM）可以修改 YAML 规则，再用语义差异报告核对影响。

<p align="center"><a href="#快速开始">快速开始</a> · <a href="#工作原理">流程</a> · <a href="#与-llm-协作">LLM</a> · <a href="#文档">文档</a> · <a href="README.md">English</a></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_3dialect_sdc_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_3dialect_sdc_capture_light.png">
    <img src="./docs/assets/real_3dialect_sdc_capture_light.png" width="100%" alt="真实编译输出的 Synopsys、Cadence、Vivado 三套 func_nom.sdc 逐行实拍对比，高亮原生引脚过滤属性与延迟原语差异。">
  </picture>
</p>

*同一工作模式在 Synopsys、Cadence 和 Vivado 下的约束输出。*

## 快速开始

**环境要求** · Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)。在仓库根目录执行以下命令。

```bash
uv venv
. .venv/bin/activate
uv pip install -e .

soc_sdc lint examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict
```

**预期结果** · 查看 `out/demo_soc/audit/signoff_audit_report.md`。示例在 LP 和 MID 模式下各报告一条 `SOC-L09` 跨电压告警。约束加载顺序见输出目录中的 `manifest.yaml`。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/demo-audit-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/demo-audit-light.png">
    <img src="docs/assets/demo-audit-light.png" width="100%" alt="demo_soc 审查报告列出了两条告警和三种分区视图">
  </picture>
</p>

*审查报告按分区视图列出裁剪的时钟发生器。`all_rtl` 保留 CPU 和 NPU 两者，`all_etm` 裁剪两者，`tapeout_mix` 只裁剪 NPU 一侧。*

## 工作原理

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture_pipeline.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture_pipeline_light.png">
    <img src="./docs/assets/architecture_pipeline_light.png" width="100%" alt="soc_sdc v2.0 编译流水线架构图：从 Excel/YAML 与上游 CRG/Pinmux 清单到三方言静态签核包。">
  </picture>
</p>

1. **输入** · 用八张工作表或一份 YAML 文件描述时序规范，读入子系统交付文件、时钟清单和引脚清单。
2. **处理** · 解析模式名称和实例路径。为各分区选择 RTL、ILM 或 ETM 视图，裁剪模型边界内的时钟。
3. **输出** · 生成静态 SDC、时钟列表和审查脚本，按清单中的顺序加载文件。

> **适用范围** · 用实际网表、时序库、寄生参数和工艺角配置执行 STA。本地 Tcl 检查只覆盖语法和命令结构。

<details>
<summary><strong>示例工作簿与编译报告</strong></summary>

### `examples/v2_demo` 示例产物

#### 八张工作表的 Excel 工作簿（`soc_top_sdc.xlsx`）

<p align="center">
  <img src="./docs/assets/real_excel_workbook_capture.png" width="100%" alt="直接读取 examples/v2_demo/soc_top_sdc.xlsx 渲染的真实工作簿截图，展示样式表头、下拉校验与 8 个工作表标签。">
</p>

#### 编译日志、输出目录与 `signoff_audit_report.md`

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_audit_and_tree_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_audit_and_tree_capture_light.png">
    <img src="./docs/assets/real_audit_and_tree_capture_light.png" width="100%" alt="soc_sdc build --strict 实机终端输出、产物目录树与真实生成的 audit/signoff_audit_report.md 截图。">
  </picture>
</p>

</details>

<details>
<summary><strong>约束生成、差异评审与时钟裁剪</strong></summary>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/before-after.svg">
    <img src="./assets/readme/zh/before-after.svg" width="100%" alt="重构前后对比：传统运行时 Tcl 约束脚本与 soc_sdc v2.0 全静态编译对比。">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/section-workflow.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/section-workflow.svg">
    <img src="./assets/readme/zh/section-workflow.svg" width="100%" alt="01 一份规范，三套方言，零运行时 Tcl。">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/workflow-board.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/workflow-board.svg">
    <img src="./assets/readme/zh/workflow-board.svg" width="100%" alt="soc_sdc 三阶段编译流水线：录入与上游输入、静态切面与 3-Bucket 求解器、Synopsys/Cadence/Vivado 三方言输出。">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/section-review.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/section-review.svg">
    <img src="./assets/readme/zh/section-review.svg" width="100%" alt="02 为 LLM 生成与人工签核而生。">
  </picture>
</p>

### 示意图与效果预览

#### 双轨录入：8-Sheet Excel ⇄ LLM 原生 `spec.yaml`

<p align="center">
  <img src="./docs/assets/excel_8sheet_preview.png" width="100%" alt="8-Sheet Excel 表单与规范 spec.yaml 双轨预览截图。">
</p>

#### 静态编译、无损互转与评审 Diff（`soc_sdc diff`）

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cli_build_and_diff.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cli_build_and_diff_light.png">
    <img src="./docs/assets/cli_build_and_diff_light.png" width="100%" alt="soc_sdc build --strict、xlsx2yaml 与 soc_sdc diff 终端输出截图，展示 HIGH 风险标记与 SOC-L05/L07 提示。">
  </picture>
</p>

#### 任意深度切面裁剪与 4 锚点 CRG 状态机（`tapeout_mix`）

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cut_pruning_flow.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cut_pruning_flow_light.png">
    <img src="./docs/assets/cut_pruning_flow_light.png" width="100%" alt="任意深度切面裁剪流程示意图：展示 RTL/ILM/ETM 分区、4 锚点状态机与 9 段静态 SDC 顺序。">
  </picture>
</p>

</details>

<details>
<summary><strong>示例与命令</strong></summary>

```text
WARN SOC-L09 [LP:hw_req_npu_to_top]: Mode 'LP': cross-voltage path 'hw_req_npu_to_top' (npu:680.0mV -> top:750.0mV)
WARN SOC-L09 [MID:hw_req_npu_to_top]: Mode 'MID': cross-voltage path 'hw_req_npu_to_top' (npu:750.0mV -> top:800.0mV)
Lint summary: 0 ERROR, 2 WARN, 0 INFO
WARN SOC-L09 [LP:hw_req_npu_to_top]: Mode 'LP': cross-voltage path 'hw_req_npu_to_top' (npu:680.0mV -> top:750.0mV)
WARN SOC-L09 [MID:hw_req_npu_to_top]: Mode 'MID': cross-voltage path 'hw_req_npu_to_top' (npu:750.0mV -> top:800.0mV)
Built manifest: out/demo_soc/manifest.yaml
Audit report:   out/demo_soc/audit/signoff_audit_report.md
```

`out/demo_soc/` 下的主要交付物：

- `synopsys/`、`cadence/`、`vivado/` — 按切面（`all_rtl`、`all_etm`、`tapeout_mix`）输出的功能态静态 `modes/func_<mode>.sdc`、5 套零建钟 `dft/case_<m>.sdc` 底座及 `clock_lists/<mode>_clocks.tcl`
- `physical/` — `stage_pre_cts.tcl`、`stage_post_cts.tcl`（自动剔除虚拟时钟）与 `corner_template.tcl`
- `audit/` — `signoff_audit_report.md` 以及网表级 `pt_tempus_self_check_<cut>_<mode>.tcl` 自检脚本
- `manifest.yaml` — 输入校验哈希、分区视图、裁剪时钟明细与 MMMC 加载顺序

### 常用工作流与 CLI 速查

```bash
# 初始化项目规范（支持带联动自动 Mask 的 8-Sheet Excel 或 LLM 友好 YAML）
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 命令行即时覆盖分区切面（rtl / ilm / etm）
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc \
  --cut-name adhoc_etm --cut u_npu_sub=etm --cut u_peri_sub=ilm

# Excel <-> YAML 无损互转与语义评审 Diff
soc_sdc xlsx2yaml examples/v2_demo/soc_top_sdc.xlsx -o work/soc_top_edited.yaml
soc_sdc diff examples/v2_demo/soc_top_sdc.xlsx work/soc_top_edited.yaml --format md -o review_diff.md
```

| 命令 | 用途 |
| :--- | :--- |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <out>` | 初始化 Excel 或 YAML 模板 + `cuts.yaml`、`cdc_rules.yaml`、`exceptions/` 脚手架 |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut ...]` | 一次编译三方言静态 SDC、5 模式 DFT、`clock_lists/`、`physical/`、`audit/`、`manifest.yaml` |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut ...]` | 仅跑 `SOC-L01`–`SOC-L15` 静态规则检查（不写产物目录） |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | 将 `spec.yaml` 转为带下拉校验与条件自动 Mask 的 8-Sheet Excel |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | 将 8-Sheet Excel 无损导出回规范 `spec.yaml` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <report>] [--exit-code]` | 专用评审 Diff（支持 `.xlsx`/`.yaml` 跨格式对比或两个编译目录对比） |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <path> -o <out.sdc>` | 离线给第三方裸 `.sdc` 注入层次前缀并标记 `# FIXME_REVIEW` |

</details>

<details>
<summary><strong>技术参考与限制</strong></summary>

### 上游 `MANIFEST` 输入、场景与层次映射

`soc_sdc` 在 `2_Instances` 中通过 `Integration_Mode = MANIFEST` 纯文件消费上游清单，不依赖上游工具运行时：

- **`CRG`（`soc_crg` v1.2+ 清单）**：将 `1_Overview` `MODE_MATRIX.CRG_Mode` 映射到 `artifacts.sdc.dialects.<synopsys|cadence|vivado>.modes.<mode>.core` 与 `dft_modes.<m>`（集成态忽略 `standalone`）。加载时校验时钟集合守恒（`(⋃ inst_clocks) ∪ external_boundary_clocks ∪ shared_root_clocks == ⋃ domains`），剥离 `# @crg_preamble_begin/end` 与 `# @crg_epilogue`，按 `2_Instances.Hier_Path` 替换 `${_crg_hp}` / `${_crg_blk_hp}`，并通过 4 类锚点（`@crg_inst`、`@crg_ext_root`、`@crg_shared_root`、`@crg_hw_req_cross`）在 ETM 切面下精准裁剪死 CRG 与死时钟。
- **`PINMUX`（`pinmux_gen` v1.3+ 清单）**：将 `MODE_MATRIX.Pinmux_Scenario`（`FUNC_BASE` 或命名场景）及 `dft_pinmux_mode_map` 映射到 `artifacts.sdc.{func_base,exceptions,scenarios,dft_modes}`；剥离 `# @pinmux_preamble_begin/end` 与 `# @pinmux_epilogue`，按 `2_Instances.Hier_Path` 与 `padring.inst_name` 静态替换 `${_pmx_hp}` / `${_pmx_padring}`，并依据 `scenario_selections.<sc>.{pads,in_muxes}` 将 `5_IO_Timing` 逻辑信号解析到物理 Pad。
- **嵌套 `SUBSYS` 交付**：`SUBSYS` 模式输出仅含本层的 `<subsys>_handoff.yaml`（携带相对路径的 `CLKEN`、`EXT_HW_REQ`、`CDC`、`Exceptions`）；顶层按 `Hier_Path`（及可选 `Parent_Inst`）自动拼接层次并随当前切面（`rtl` / `ilm` / `etm`）过滤。

### 静态 SDC 编译与 STA 签核的边界（范围与限制）

`soc_sdc` 定位为**编译期静态 SDC 编译器**，而非 STA 引擎：

- **`soc_sdc` 负责**：编译零运行时 Tcl 的确定性静态 `.sdc`（严格 9 段顺序，确保 Layer 1 异步兜底位于 Layer 2 CDC/CLKEN 之前）、零建钟 DFT Case 底座、静态 `clock_lists/`、排除虚拟时钟的 `physical/` 骨架、语义评审 Diff 与 `SOC-L01`–`SOC-L15` 静态一致性门禁。
- **STA 签核仍由后端/EDA 流程负责**：读入真实综合/布局布线网表、Liberty/SPEF 寄生参数、各 Corner 的 Derate/POCV/Uncertainty（通过 `physical/corner_template.tcl` 接管）、测试时钟定义（Tessent/TestMAX/Modus 或 `EXT_DFT_SDC`），并在 PrimeTime/Tempus 中运行生成的 `audit/pt_tempus_self_check_*.tcl` 排查网表空集合。
- **已知限制**：
  - 多 CRG 之间的时钟拼装归口 `soc_crg` 完成，`soc_sdc` 禁止将某颗 CRG 的 `EXPAND` 多时钟口喂给另一颗独立 CRG（`SOC-L12`）。
  - 传统无层次变量的 `RAW_IP`（`DIRECT`）需先离线运行 `soc_sdc import-raw-sdc` 并人工清零 `# FIXME_REVIEW`；`current_instance` 会被直接拦截（`SOC-L14`）。
  - 可选本地 `tclsh` 沙箱仅做 Tcl 语法与命令形态检查，无法替代商业 EDA 在真实网表上的对象匹配检查。

结合模式周期核对时钟清单中的 `clken` 和 `hw_req`。对静态配置寄存器，逐条确认 `7_Exceptions` 中的 `FP`、`CASE` 规则或 `6_CDC` 中的 `QUASI_STATIC` 分类符合设计意图。仅凭寄存器是配置用途，无法判定可以放宽该路径的时序要求。

</details>

## 与 LLM 协作

把[用户指南第 3 节](docs/user_guide_zh.md)、导出的 YAML、`cuts.yaml` 和引用的清单交给模型。YAML 与原工作簿放在同一目录，保留相对路径。评审实际工程时一并提供相关的 `cdc_rules.yaml` 和 `exceptions/*.sdc`。

完成快速开始后，可让有终端权限的编程助手在仓库根目录运行以下命令。使用普通聊天窗口时，在本地运行命令，把相关输出和提示词一起发给模型。

```bash
spec=examples/v2_demo/soc_top_sdc
soc_sdc xlsx2yaml "$spec.xlsx" -o "$spec.review.yaml"
soc_sdc lint "$spec.review.yaml" --strict
soc_sdc diff "$spec.xlsx" "$spec.review.yaml" --format md --exit-code
```

**示例提示词**

> 解释 `hw_req_npu_to_top` 在 LP 和 MID 模式下的 `SOC-L09` 告警。逐模式列出源端和目的端电压，引用对应的清单条目，并列出需要低功耗团队确认的事项。保留原有时序例外。

**核对回答** · 示例在 LP 模式下从 680 mV 跨到 750 mV，在 MID 模式下从 750 mV 跨到 800 mV。仅转换格式时，语义差异应为零。修改 YAML 后重新运行 `lint` 和 `diff`。加上 `--exit-code` 时，存在差异会返回 1。重新构建前逐项评审，重点检查新增的伪路径和放宽的时序限制。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/diff-proof.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/diff-proof.svg">
    <img src="./assets/readme/zh/diff-proof.svg" width="100%" alt="soc_sdc diff 语义签核评审输出卡片，展示 HIGH/MEDIUM/LOW 风险分级与评审提示。">
  </picture>
</p>

*示意图展示规范变更后的风险分类。仅转换文件格式时不应产生这些变更。*

## 文档

| 资料 | 内容 |
| --- | --- |
| [用户指南](docs/user_guide_zh.md) · [User guide](docs/user_guide_en.md) | 工作表、工作模式、分区视图和 STA 工具接入 |
| [开发指南](docs/dev_guide_zh.md) · [Developer guide](docs/dev_guide_en.md) | 时钟裁剪、规则检查和编译器测试 |
| [示例](examples/v2_demo) | 芯片时序规范与上游清单 |

## SoC 开发工具集

在 `2_Instances` 中选择 `MANIFEST` 模式来读取时钟或引脚数据。按集成后的 RTL 实例层次填写 `Hier_Path`。

| 工具 | 使用场景 |
| --- | --- |
| [`csr_gen`](https://github.com/NuIIDEATH/soc_csr_gen) | 为时序例外评审提供静态配置寄存器定义。 |
| [`soc_crg`](https://github.com/NuIIDEATH/soc_crg) | 通过 CRG 清单导入时钟、周期和 DFT 约束。 |
| [`pinmux_gen`](https://github.com/NuIIDEATH/pinmux) | 通过引脚清单解析各场景的信号与焊盘映射。 |
| [`MICA`](https://github.com/NuIIDEATH/MICA) | 用导出 RTL 的实例名填写时序规范。 |
| **`soc_sdc`** | 按工作模式和分区视图编译时序约束。 |
| [`soc_upf`](https://github.com/NuIIDEATH/upf_gen) | 在相同工作模式下检查低功耗意图，配合时序分析。 |

## 许可证

[MIT License](./LICENSE) © 2026 NullDEATH☆
