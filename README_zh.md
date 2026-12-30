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
  <img src="https://img.shields.io/badge/tests-43%20passed-16a34a?style=flat-square" alt="43 tests passed">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-475569?style=flat-square" alt="MIT License"></a>
</p>

`soc_sdc` 是一款纯 Python 实现的 **编译期静态 SoC / 子系统时序约束编译器**。它以结构化 **8-Sheet Excel** 或 **LLM 友好 `spec.yaml`** 为入口，结合 Git 文本规则（`cuts.yaml`、`cdc_rules.yaml`、`exceptions/*.sdc`）、上游 `soc_crg`（v1.2+）与 `pinmux_gen`（v1.3+）清单以及嵌套子系统交付件，单次构建即可一次性产出面向 **Synopsys**、**Cadence** 与 **Vivado** 的确定性、全静态、零运行时 Tcl 约束包。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/before-after.svg">
    <img src="./assets/readme/zh/before-after.svg" width="100%" alt="重构前后对比：传统运行时 Tcl 约束脚本与 soc_sdc v2.0 全静态编译对比。">
  </picture>
</p>

## 整体架构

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

## 快速上手与简明用法

环境要求：Python 3.10+（本地沙箱校验可选 `tclsh`）。

```bash
# 安装
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# 1. 初始化项目规范（可选带下拉校验的 8-Sheet Excel 或 LLM 友好 YAML）
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. 静态门禁检查并一次性编译三套方言（synopsys/、cadence/、vivado/）
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict

# 3. 命令行即时覆盖分区切面（rtl / ilm / etm）
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc \
  --cut-name adhoc_etm --cut u_npu_sub=etm --cut u_peri_sub=ilm
```

### CLI 子命令速查

| 命令 | 用途 |
| :--- | :--- |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <out>` | 初始化 Excel 或 YAML 模板 + `cuts.yaml`、`cdc_rules.yaml`、`exceptions/` 脚手架 |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut ...]` | 一次编译三方言静态 SDC、5 模式 DFT、`clock_lists/`、`physical/`、`audit/`、`manifest.yaml` |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut ...]` | 仅跑 `SOC-L01`–`SOC-L15` 静态签核门禁（适合 CI PR Gate） |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | 将 LLM/Git `spec.yaml` 转为带样式与下拉校验的 8-Sheet Excel |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | 将 8-Sheet Excel 无损导出回规范 `spec.yaml` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <report>] [--exit-code]` | 专用签核评审 Diff（支持 `.xlsx`/`.yaml` 跨格式对比或两个编译目录对比） |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <path> -o <out.sdc>` | 离线给第三方裸 `.sdc` 注入层次前缀并标记 `# FIXME_REVIEW` |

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

## 实拍图（直接采自 `examples/v2_demo` 真实产物）

### 1. 真实 8-Sheet Excel 工作簿实拍（`soc_top_sdc.xlsx`）

<p align="center">
  <img src="./docs/assets/real_excel_workbook_capture.png" width="100%" alt="直接读取 examples/v2_demo/soc_top_sdc.xlsx 渲染的真实工作簿截图，展示样式表头、下拉校验与 8 个工作表标签。">
</p>

### 2. 三方言真实编译产物逐行对比（`synopsys/` · `cadence/` · `vivado/`）

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_3dialect_sdc_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_3dialect_sdc_capture_light.png">
    <img src="./docs/assets/real_3dialect_sdc_capture_light.png" width="100%" alt="真实编译输出的 Synopsys、Cadence、Vivado 三套 func_nom.sdc 逐行实拍对比，高亮原生引脚过滤属性与延迟原语差异。">
  </picture>
</p>

### 3. 真实终端编译、产物目录树与 `signoff_audit_report.md` 实拍

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_audit_and_tree_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_audit_and_tree_capture_light.png">
    <img src="./docs/assets/real_audit_and_tree_capture_light.png" width="100%" alt="soc_sdc build --strict 实机终端输出、产物目录树与真实生成的 audit/signoff_audit_report.md 截图。">
  </picture>
</p>

## 示意图与效果预览

### 1. 双轨录入：8-Sheet Excel ⇄ LLM 原生 `spec.yaml`

<p align="center">
  <img src="./docs/assets/excel_8sheet_preview.png" width="100%" alt="8-Sheet Excel 表单与规范 spec.yaml 双轨预览截图。">
</p>

### 2. 静态编译、无损互转与签核评审 Diff（`soc_sdc diff`）

```bash
soc_sdc xlsx2yaml examples/v2_demo/soc_top_sdc.xlsx -o work/soc_top_edited.yaml
soc_sdc diff examples/v2_demo/soc_top_sdc.xlsx work/soc_top_edited.yaml --format md -o review_diff.md
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cli_build_and_diff.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cli_build_and_diff_light.png">
    <img src="./docs/assets/cli_build_and_diff_light.png" width="100%" alt="soc_sdc build --strict、xlsx2yaml 与 soc_sdc diff 终端输出截图，展示 HIGH 风险标记与 SOC-L05/L07 提示。">
  </picture>
</p>

### 3. 任意深度切面裁剪与 4 锚点 CRG 状态机（`tapeout_mix`）

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cut_pruning_flow.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cut_pruning_flow_light.png">
    <img src="./docs/assets/cut_pruning_flow_light.png" width="100%" alt="任意深度切面裁剪流程示意图：展示 RTL/ILM/ETM 分区、4 锚点状态机与 9 段静态 SDC 顺序。">
  </picture>
</p>

## 完整文档

| 文档 | 简体中文 | English |
| :--- | :--- | :--- |
| **用户手册** — 完整 CLI、8-Sheet 填表、`spec.yaml`、切面、PT/Tempus/Innovus/Vivado 接入、`SOC-L01`–`SOC-L15` | [docs/user_guide_zh.md](./docs/user_guide_zh.md) | [docs/user_guide_en.md](./docs/user_guide_en.md) |
| **开发文档** — 内部架构、IR 模型、4 锚点状态机、3-Bucket 求解器、二次扩展、14 组测试体系 | [docs/dev_guide_zh.md](./docs/dev_guide_zh.md) | [docs/dev_guide_en.md](./docs/dev_guide_en.md) |

## 开源协议

[MIT License](./LICENSE) © 2026 NullDEATH☆
