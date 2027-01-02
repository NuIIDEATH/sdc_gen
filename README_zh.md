<p align="right">
  <a href="./README.md">English</a> · <strong>简体中文</strong> ·
  <a href="./docs/user_guide_zh.md">用户手册</a> · <a href="./docs/dev_guide_zh.md">开发文档</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/hero.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/hero.svg">
    <img src="./assets/readme/zh/hero.svg" width="100%" alt="soc_sdc v2.0：一份规范编译输出 Synopsys、Cadence 与 Vivado 三套零运行时 Tcl 签核约束。">
  </picture>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v2.0.0-0369a1?style=flat-square" alt="Version v2.0.0">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/dialects-Synopsys%20%7C%20Cadence%20%7C%20Vivado-15803d?style=flat-square" alt="Synopsys, Cadence, Vivado">
  <img src="https://img.shields.io/badge/runtime%20Tcl-zero-0f766e?style=flat-square" alt="Zero runtime Tcl">
  <img src="https://img.shields.io/badge/spec-Excel%20%E2%87%84%20YAML-6d28d9?style=flat-square" alt="Excel and YAML">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-475569?style=flat-square" alt="MIT License"></a>
</p>

`soc_sdc` 以 8-Sheet Excel 或规范 `spec.yaml`、Git 文本规则、`soc_crg`/`pinmux_gen` 清单及嵌套子系统交付件为输入，编译产出面向 Synopsys、Cadence 与 Vivado 的零运行时 Tcl 全静态 SDC 约束包，服务于 SoC 与子系统的综合、实现与 STA 流程。

<p align="center"><a href="#快速开始">快速开始</a> · <a href="#soc-开发工具集">SoC 开发工具集</a> · <a href="#文档">文档</a></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/before-after.svg">
    <img src="./assets/readme/zh/before-after.svg" width="100%" alt="重构前后对比：传统运行时 Tcl 约束脚本与 soc_sdc v2.0 全静态编译对比。">
  </picture>
</p>

## 快速开始

环境要求：Python 3.10+（本地 Tcl 语法/沙箱检查可选 `tclsh`）。

```bash
# 1. 安装
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# 2. 对内置 SoC 示例执行静态门禁检查并一次性编译三套方言
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict
```

预期输出：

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

## 工作原理

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture_pipeline.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture_pipeline_light.png">
    <img src="./docs/assets/architecture_pipeline_light.png" width="100%" alt="soc_sdc v2.0 编译流水线架构图：从 Excel/YAML 与上游 CRG/Pinmux 清单到三方言静态签核包。">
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

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/section-review.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/section-review.svg">
    <img src="./assets/readme/zh/section-review.svg" width="100%" alt="02 为 LLM 生成与人工签核而生。">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/diff-proof.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/diff-proof.svg">
    <img src="./assets/readme/zh/diff-proof.svg" width="100%" alt="soc_sdc diff 语义签核评审输出卡片，展示 HIGH/MEDIUM/LOW 风险分级与评审提示。">
  </picture>
</p>

### 实拍图（直接采自 `examples/v2_demo` 真实产物）

#### 1. 真实 8-Sheet Excel 工作簿实拍（`soc_top_sdc.xlsx`）

<p align="center">
  <img src="./docs/assets/real_excel_workbook_capture.png" width="100%" alt="直接读取 examples/v2_demo/soc_top_sdc.xlsx 渲染的真实工作簿截图，展示样式表头、下拉校验与 8 个工作表标签。">
</p>

#### 2. 三方言真实编译产物逐行对比（`synopsys/` · `cadence/` · `vivado/`）

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_3dialect_sdc_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_3dialect_sdc_capture_light.png">
    <img src="./docs/assets/real_3dialect_sdc_capture_light.png" width="100%" alt="真实编译输出的 Synopsys、Cadence、Vivado 三套 func_nom.sdc 逐行实拍对比，高亮原生引脚过滤属性与延迟原语差异。">
  </picture>
</p>

#### 3. 真实终端编译、产物目录树与 `signoff_audit_report.md` 实拍

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_audit_and_tree_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_audit_and_tree_capture_light.png">
    <img src="./docs/assets/real_audit_and_tree_capture_light.png" width="100%" alt="soc_sdc build --strict 实机终端输出、产物目录树与真实生成的 audit/signoff_audit_report.md 截图。">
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

## SoC 开发工具集

在典型的 SoC 流程中，`soc_sdc` 直接读取 `soc_crg` 与 `pinmux_gen` 的时序清单，工程师需按 `MICA` 集成后的 RTL 层次填写 `2_Instances.Hier_Path`，再编译输出面向 Synopsys、Cadence 与 Vivado 的静态 SDC 包。其余工具可按需配合用于寄存器 RTL 或 UPF 低功耗约束。

| 工具 | 用途 | 在本仓中的协作方式 |
| :--- | :--- | :--- |
| [`csr_gen`](https://github.com/NuIIDEATH/soc_csr_gen) | 寄存器 RTL 与软件头文件 | 生成静态配置寄存器，可在 `7_Exceptions`（`FP`/`CASE`）或 `6_CDC`（`QUASI_STATIC`）中引用。 |
| [`soc_crg`](https://github.com/NuIIDEATH/soc_crg) | 时钟与复位生成 | 直接清单输入，提供时钟、各模式周期、时钟域、`clken`/`hw_req` 元数据及带锚点核心/DFT SDC。 |
| [`pinmux_gen`](https://github.com/NuIIDEATH/pinmux) | 引脚复用与 I/O 控制 | `CHIP_TOP` 直接清单输入，提供各场景/DFT Case SDC 及逻辑信号到物理 Pad 的映射。 |
| [`MICA`](https://github.com/NuIIDEATH/MICA) | RTL 集成与层次封装 | 确定顶层与子系统 RTL 实例层次，对应 `2_Instances.Hier_Path` 与 `cuts.yaml`。 |
| **`soc_sdc`**（本项目） | 时序约束（SDC） | 将 CRG/Pinmux 清单、子系统交付件与时序规范编译为三方言全静态 SDC 包。 |
| [`soc_upf`](https://github.com/NuIIDEATH/upf_gen) | 低功耗意图（UPF） | 在多电压 STA/PnR 中提供并行 UPF 低功耗意图，配合 `SOC-L09` 跨电压告警使用。 |

## 文档

| 文档 | 简体中文 | English |
| :--- | :--- | :--- |
| **用户手册** — 完整 CLI、8-Sheet 填表、`spec.yaml`、切面、PT/Tempus/Innovus/Vivado 接入、`SOC-L01`–`SOC-L15` | [docs/user_guide_zh.md](./docs/user_guide_zh.md) | [docs/user_guide_en.md](./docs/user_guide_en.md) |
| **开发文档** — 内部架构、IR 模型、4 锚点状态机、3-Bucket 求解器、二次扩展与测试结构 | [docs/dev_guide_zh.md](./docs/dev_guide_zh.md) | [docs/dev_guide_en.md](./docs/dev_guide_en.md) |

### 开源协议

[MIT License](./LICENSE) © 2026 NullDEATH☆
