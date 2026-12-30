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

`soc_sdc` 将结构化 **8-Sheet Excel** 或 **LLM 友好 `spec.yaml`** 时序规范——结合上游 `soc_crg`（v1.2+）、`pinmux_gen`（v1.3+）清单与嵌套子系统交付件——单次静态编译为面向 **Synopsys**、**Cadence** 与 **Vivado** 的确定性、全静态 `.sdc` 约束包。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/before-after.svg">
    <img src="./assets/readme/zh/before-after.svg" width="100%" alt="重构前后对比：传统运行时 Tcl 约束脚本与 soc_sdc v2.0 全静态编译对比。">
  </picture>
</p>

## 快速上手

环境要求：Python 3.10+（本地沙箱校验可选 `tclsh`）。

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

创建新项目模板，或直接编译自带 SoC 示例：

```bash
# 1. 初始化项目规范（可选带下拉校验的 Excel 或 LLM 友好 YAML）
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. 静态门禁检查并一次性编译三套方言（synopsys/、cadence/、vivado/）+ physical/ + audit/
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict
```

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
    <img src="./assets/readme/zh/workflow-board.svg" width="100%" alt="soc_sdc 三阶段编译流水线：输入规范、编译期裁剪求解与三家 EDA 静态签核包。">
  </picture>
</p>

- **一次构建输出三套方言**：自动生成对称的 `synopsys/`、`cadence/`、`vivado/` 目录，完整适配三家原生引脚/单元过滤属性、`-datapath_only` / `-ignore_clock_latency` 及虚拟时钟安全的物理阶段脚本。
- **任意深度 ETM / ILM / RTL 切面**：通过 `cuts.yaml` 或命令行 `--cut u_npu_sub=etm` 自由混搭切面；自动裁剪死 CRG 与死时钟、无损重发存活共享根时钟，静态拦截 ETM 反向出钟（`SOC-L13`）。
- **一等公民 DFT 与后端交接**：输出 5 模式零时钟 DFT 底座（`stuckat_*`、`atspeed_*`、`mbist`）、静态 `clock_lists/`、兼容 Innovus MMMC 交互模式的 `physical/stage_{pre,post}_cts.tcl` 以及真网表自检脚本 `audit/pt_tempus_self_check_*.tcl`。
- **老旧第三方 IP 接入**：`soc_sdc import-raw-sdc` 离线注入层次前缀（安全处理嵌套 `[list ...]` 与总线下标），并在跨作用域危险语句上方标记 `# FIXME_REVIEW`。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/section-review.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/section-review.svg">
    <img src="./assets/readme/zh/section-review.svg" width="100%" alt="02 为 LLM 生成与人工签核而生。">
  </picture>
</p>

支持在 8-Sheet Excel 与规范 `spec.yaml` 之间无损双向互转，并通过专用语义 Diff 快速完成签核评审：

```bash
# Excel 与 YAML 双向无损互转
soc_sdc xlsx2yaml work/soc_top_sdc.xlsx -o work/soc_top_sdc.yaml
soc_sdc yaml2xlsx work/soc_top_sdc.yaml -o work/soc_top_sdc.xlsx

# 专用签核评审 Diff（支持 .xlsx/.yaml 跨格式对比 或 两个编译产物目录对比）
soc_sdc diff baseline/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/zh/dark/diff-proof.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/zh/diff-proof.svg">
    <img src="./assets/readme/zh/diff-proof.svg" width="100%" alt="soc_sdc diff 实测输出示例：展示时钟周期与新增 false path 的 HIGH 风险标记及 SOC-L05/L07 评审提醒。">
  </picture>
</p>

## 完整文档

| 文档 | 简体中文 | English |
| :--- | :--- | :--- |
| **用户手册** — CLI、8-Sheet Excel、`spec.yaml`、切面、EDA 接入、`SOC-L01`–`SOC-L15` | [docs/user_guide_zh.md](./docs/user_guide_zh.md) | [docs/user_guide_en.md](./docs/user_guide_en.md) |
| **开发文档** — 架构、IR 模型、4 锚点状态机、求解器、二次扩展、测试体系 | [docs/dev_guide_zh.md](./docs/dev_guide_zh.md) | [docs/dev_guide_en.md](./docs/dev_guide_en.md) |

## 开源协议

[MIT License](./LICENSE) © 2026 NullDEATH☆
