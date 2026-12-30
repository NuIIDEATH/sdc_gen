# `soc_sdc` v2.0 — 编译期全静态多方言 SoC SDC 编译器

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

<p align="center">
  <a href="docs/user_guide_zh.md">用户手册 (中文)</a> ·
  <a href="docs/user_guide_en.md">User Guide (EN)</a> ·
  <a href="docs/dev_guide_zh.md">开发文档 (中文)</a> ·
  <a href="docs/dev_guide_en.md">Developer Guide (EN)</a>
</p>

`soc_sdc` 是一款纯 Python 实现的 **编译期静态 SoC / 子系统时序约束编译器**。它以结构化 **8-Sheet Excel** 或 **LLM 友好的 `spec.yaml`** 为入口，结合 Git 文本规则（`cuts.yaml`、`cdc_rules.yaml`、`exceptions/*.sdc`）、上游 `soc_crg`（v1.2+）与 `pinmux_gen`（v1.3+）清单以及子系统 Self-Only 交付件，单次构建即可一次性产出面向 **Synopsys（PrimeTime / Fusion Compiler）**、**Cadence（Tempus / Genus / Innovus）** 与 **AMD Vivado（XDC）** 的确定性、全静态、零运行时 Tcl 约束包。

![soc_sdc v2.0 编译流水线架构图](docs/assets/architecture_pipeline.png)

---

## 核心特性

- **零运行时 Tcl**：产出的 `.sdc` 文件不含任何 `proc`、`::SOC_*` / `::CRG_*` 全局数组、`switch`/`foreach` 状态机与 `current_instance`，所有路径、周期、时钟集合在编译期展平为字面量。
- **单次构建输出三套方言**：一次 `soc_sdc build` 自动生成对称的 `synopsys/`、`cadence/`、`vivado/` 目录，严格适配各家实机签核属性（Synopsys `pin_direction`/`is_clock_pin`、Cadence `direction`/`is_clock`、Vivado `DIRECTION`/`!IS_CLOCK` 与 `full_name`/`NAME` 子树过滤）。
- **双轨录入（8-Sheet Excel ⇄ LLM `spec.yaml`）**：人工可通过带下拉校验的 8-Sheet Excel 编辑，LLM 与 Git PR 流程可直接读写标准 `spec.yaml`（Schema v2.0），并支持 `yaml2xlsx` / `xlsx2yaml` 无损互转。
- **专用签核评审 Diff（`soc_sdc diff`）**：支持任意 `.xlsx`/`.yaml` 跨格式 Spec 对比及两个编译输出目录的语义对比，按业务主键对齐（重排不误报），自动划分 `HIGH` / `MEDIUM` / `LOW` 风险等级并生成 Markdown 签核清单。
- **任意深度切面引擎（Cut Profile Engine）**：在任意层次深度自由混搭 `rtl` / `ilm` / `etm` 分区；内置 4 类 CRG 锚点状态机（`@crg_inst`、`@crg_ext_root`、`@crg_shared_root`、`@crg_hw_req_cross`）、双桶分流（确保 L2 CDC 严格位于 Section 6 之后）与 `SOC-L13` ETM 反向出钟拦截。
- **清晰前后端边界与真网表自检**：内置 5 模式零时钟 DFT 底座、静态 `clock_lists/`、虚拟时钟隔离且兼容 Innovus MMMC 交互模式的 `physical/stage_{pre,post}_cts.tcl`，以及兼容 PrimeTime 与 Tempus（Stylus/Legacy）的真网表空集合自检脚本。

---

## 效果预览

### 1. 双轨编辑：8-Sheet Excel ⇄ LLM 原生 `spec.yaml`

![Excel 与 YAML 双轨预览](docs/assets/excel_8sheet_preview.png)

### 2. 静态编译、无损互转与签核评审 Diff

![CLI 编译与评审 Diff 终端截图](docs/assets/cli_build_and_diff.png)

### 3. 任意深度切面裁剪与 4 类 CRG 锚点状态机（`tapeout_mix`）

![切面裁剪流程示意图](docs/assets/cut_pruning_flow.png)

---

## 文档导航

| 读者角色 | 中文文档 | English Docs | 核心内容 |
| :--- | :--- | :--- | :--- |
| **芯片前端 / STA / PD 用户** | [用户手册](docs/user_guide_zh.md) | [User Guide](docs/user_guide_en.md) | 安装、7 个 CLI 子命令、LLM `spec.yaml` + `yaml2xlsx`/`xlsx2yaml` + `soc_sdc diff` 工作流、`SUBSYS → RAW_IP → CHIP_TOP` 层次集成、8-Sheet 逐页填表指南、Git 规则与模板、切面配置、PT/Tempus/Innovus/Vivado 接入与 `SOC-L01`–`SOC-L15` 排查 |
| **工具开发与二次扩展** | [开发文档](docs/dev_guide_zh.md) | [Developer Guide](docs/dev_guide_en.md) | 模块依赖架构、核心 IR 数据模型、上游清单契约与集合守恒校验、4 锚点状态机与双桶分流、3-Bucket `ClockRelations` 算法、三方言工厂、`tclsh` 沙箱校验器、新增模板/规则/方言扩展指南与 14 组测试矩阵 |

---

## 快速上手

### 安装

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

soc_sdc --version
# soc_sdc 2.0.0
```

### 60 秒体验全流程

```bash
# 1. 初始化项目模板（可选 Excel 或 LLM 友好 YAML）
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. 静态门禁检查并编译自带示例（一次性生成 synopsys / cadence / vivado / physical / audit）
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict

# 3. Excel 与 YAML 双向无损转换 + 生成 Markdown 评审 Diff
soc_sdc xlsx2yaml examples/v2_demo/soc_top_sdc.xlsx -o work/soc_top_sdc.yaml
soc_sdc diff examples/v2_demo/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md

# 4. 运行真实 5-CRG x 4-Mode + 29-Pad Pinmux 端到端 SoC 仿真与 43 项自动化测试
python examples/real_soc_sim/run_real_soc_sim.py
pytest -v
```

---

## 商业 EDA 实机验证覆盖

已结合实产 `soc_crg`（v1.2）与 `pinmux_gen`（v1.3）清单及可综合 5-CRG SoC 顶层网表完成多工具实测：

| 工具 / 流程 | 关键适配与验证点 |
| :--- | :--- |
| **Synopsys PrimeTime / DC / FC** | `pin_direction == in && is_clock_pin == false`、`-ignore_clock_latency`、`-asynchronous -allow_paths`、`report_exceptions -ignored` |
| **Cadence Genus / Tempus Stylus / Innovus** | `direction == in && is_clock == false`、`full_name =~ ...` 子树检索、`-master_clock ... -add`、Section 8 全量空集合保护（零 `TCLNL-305`）、`report_path_exceptions`、Innovus MMMC 交互模式自动守护 |
| **AMD Vivado XDC** | `DIRECTION == IN && !IS_CLOCK`、`NAME =~ ...`、`-datapath_only`、`[llength ...]`、`# Load with: read_xdc -unmanaged <file>` |
| **Python CI 门禁** | 14 组 `pytest`（43 项测试）、`tclsh` 安全沙箱校验器、`ruff check` 与 `ruff format --check` 零告警 |

---

## 开源协议

[MIT License](LICENSE) © 2026 NullDEATH☆
