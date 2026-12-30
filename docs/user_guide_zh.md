# `soc_sdc` v2.0 用户手册

<p>
  <a href="user_guide_en.md">English</a> · <strong>简体中文</strong> ·
  <a href="../README_zh.md">README</a> · <a href="dev_guide_zh.md">开发文档</a>
</p>

本手册面向 SoC 前端集成、STA、DFT 与后端物理设计（PD）工程师，完整介绍 `soc_sdc` v2.0 的日常使用方法、LLM `spec.yaml` 工作流、签核评审 `diff` 以及各家商业 EDA 接入实践。

---

## 目录

1. [安装与环境要求](#1-安装与环境要求)
2. [CLI 命令参考](#2-cli-命令参考)
3. [LLM 友好 `spec.yaml`、双向互转与签核评审 Diff](#3-llm-友好-specyaml双向互转与签核评审-diff)
4. [层次化集成工作流（`SUBSYS` → `RAW_IP` → `CHIP_TOP`）](#4-层次化集成工作流subsys--raw_ip--chip_top)
5. [8-Sheet Excel 表单逐页填表指南](#5-8-sheet-excel-表单逐页填表指南)
6. [Git 文本规则与自定义模板](#6-git-文本规则与自定义模板)
7. [切面配置（`cuts.yaml`）与命令行临时覆盖](#7-切面配置cutsyaml与命令行临时覆盖)
8. [商业 EDA 接入指南（PrimeTime / Tempus / Innovus / Vivado）](#8-商业-eda-接入指南primetime--tempus--innovus--vivado)
9. [真实网表签核自检脚本](#9-真实网表签核自检脚本)
10. [输出目录结构](#10-输出目录结构)
11. [静态门禁规则（`SOC-L01` – `SOC-L15`）与排错](#11-静态门禁规则soc-l01--soc-l15与排错)

---

## 1. 安装与环境要求

- **Python**：`>= 3.10`
- **依赖**：`openpyxl >= 3.1`、`pyyaml >= 6.0`
- **可选**：`tclsh`（用于运行本地安全沙箱校验器与自动化测试）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

soc_sdc --version
# soc_sdc 2.0.0
```

或使用 `uv`：

```bash
uv sync
uv run soc_sdc --version
```

---

## 2. CLI 命令参考

`soc_sdc` 提供 7 个子命令：

| 子命令 | 功能说明 | 退出码 |
| :--- | :--- | :---: |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <out>` | 初始化 8-Sheet Excel 或 `spec.yaml` 模板（省略 `--format` 时按后缀自动判断），同时生成 `cuts.yaml`（`chip_top`）、`cdc_rules.yaml` 与 `exceptions/README_example.sdc`。 | `0` |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut-name <name> --cut <hier>=<view> ...]` | 接受 `.xlsx` 或 `.yaml`/`.yml`，一次性编译输出 `synopsys/`、`cadence/`、`vivado/` 三套全静态包、`manifest.yaml`、`<subsys>_handoff.yaml`（`SUBSYS`）、`physical/` 与 `audit/`。 | `0` / 有 `ERROR` 返回 `1` |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut-name <name> --cut <hier>=<view> ...]` | 仅执行 `SOC-L01`–`SOC-L15` 静态门禁检查，不落盘编译产物，适合 CI PR Gate。 | `0` / 有 `ERROR` 返回 `1` |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | 将 `spec.yaml` 转为带样式与下拉校验的 8-Sheet Excel（默认无损保留 `INCLUDE`/`FILE` 外链，`--inline` 展平）。 | `0` |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | 将 8-Sheet Excel 无损导出为规范 `spec.yaml`。 | `0` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <report>] [--no-expand] [--dialect synopsys\|cadence\|vivado\|all] [--include-comments] [--exit-code]` | 专用签核评审语义 Diff：支持任意两份 Spec（`.xlsx`/`.yaml` 跨格式）或两个编译输出目录对比。 | `0`（加 `--exit-code` 且有差异时返回 `1`） |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <inst_hier> -o <out.sdc>` | 离线转换无层次变量的第三方裸 `.sdc`，自动补全 `<inst_hier>/` 前缀（兼容嵌套 `[list ...]`）并在危险语句上方注入 `# FIXME_REVIEW`。 | `0` |

### 常用构建与门禁参数

- `--strict`：将 `WARN` 升级为 `ERROR`（未绑定 `EXT_HW_REQ` `SOC-L06`、缺失 `Owner`/`Reason` `SOC-L07`）。
- `--cut-name <name>`：命令行临时切面名（仅传 `--cut` 时默认 `"cli_cut"`）。
- `--cut <hier>=<rtl|ilm|etm>`：可重复指定，按完整层次路径或 `Inst_ID` 临时覆盖切面视图。

---

## 3. LLM 友好 `spec.yaml`、双向互转与签核评审 Diff

![Excel 与 YAML 双轨预览](assets/excel_8sheet_preview.png)

### 3.1 `spec.yaml`（Schema v2.0）格式说明

`spec.yaml` 与 8-Sheet Excel 严格 1:1 对应，适合 LLM 生成与 Git 代码评审，可直接送入 `soc_sdc build` / `lint` / `diff`：

```yaml
schema_version: "2.0"
overview:
  chip_name: demo_soc
  scope: CHIP_TOP # CHIP_TOP | SUBSYS
  top_module: demo_soc_top
  cdc_default_max_delay: 20.0
  cdc_sync_margin: 0.8
  cuts_file: cuts.yaml
  dft_no_scan_en: true
  dft_pinmux_mode_map:
    stuckat_shift: scan
    stuckat_capture: scan
    atspeed_shift: scan
    atspeed_capture: scan
    mbist: scan
  dft_emit_basic_clks: false
  scan_clk_port: dft_scan_clk
  scan_clk_period_ns: 20.0
  atspeed_use_func_clks: true
  strip_internal_anchors: true

modes:
  - chip_mode: TURBO
    crg_mode: TURBO
    pinmux_scenario: func_qspi_boot
    active: true
    description: 峰值频率签核模式

instances:
  - inst_id: top_crg_wrap
    type: CRG # CRG | PINMUX | SUBSYS | HARD_MACRO | RAW_IP | EXT_DFT_SDC
    hier_path: ""
    manifest_or_file: ../crg_out/soc_full_sdc_manifest.yaml
    integration_mode: MANIFEST

macro_clocks:
  - clk_name: ddr_dfi_clk
    inst_id: ddr_phy
    target_type: PIN # PIN | PORT | VIRTUAL
    rel_pin_or_port: dfi_clk_out
    period_ns: 2.0
    duty_pct: 50.0
    domain: dom_ddr_dfi
    mode_scope: ALL
    cut_scope: ALL # ALL | ETM_ONLY

links:
  - link_id: LNK_CPU_CLKEN
    kind: CLKEN # CLKEN | EXT_HW_REQ
    mode_scope: ALL
    view_scope: INTERNAL # INTERNAL | INTERFACE
    crg_inst: top_crg_wrap
    crg_signal: cpu_cluster0__aclken_cpu_dbg
    peer_clk_or_pattern: u_cpu_sub/u_dbg_apb/*
    owner: alice
    reason: Debug APB 多周期使能路径

pad_interfaces: # 当 scope == SUBSYS 时改用 boundary_budgets
  - if_id: IF_QSPI_DATA
    signal_or_pad: QSPI0_IO0; QSPI0_IO1
    direction: OUT
    mode_scope: ALL
    timing_type: SYS_SYNC # ASYNC | SYS_SYNC | TEMPLATE
    ref_clock: clk_sys_div4
    use_vclk: false
    max_delay_ns: 2.0
    min_delay_ns: 0.2
    derived_clk_signal: QSPI0_CLK

cdc_rules:
  - rule_id: CDC_TOP_FIFO
    type: BRIDGE # GLOBAL | BRIDGE | INST | INCLUDE
    mode_scope: ALL
    view_scope: INTERFACE
    src_clk: clk_axi_fab
    dst_clk: clk_ddr_ctrl
    ref_or_template_or_file: std_async_fifo
    target_pattern: u_ddr_ctrl/u_afifo
    stages: 2
    margin: 0.8
    owner: eve
    reason: DDR 异步 FIFO

exceptions:
  - ex_id: EX_TOP_MCP
    type: MCP # FP | MCP | CASE | RAW_SDC | FILE
    mode_scope: ALL
    stage_scope: PRE_CTS
    view_scope: INTERNAL
    from: clk_axi_fab
    to: cell:u_slow_bus/dst_reg*
    value_or_sdc: "4:2"
    owner: eve
    reason: 慢速总线 4 周期多周期路径

clock_groups: []
```

> **LLM 容错设计**：解析器自动兼容常见别名（`type`/`inst_type`/`rule_type`/`ex_type`、`from`/`from_obj`、`to`/`to_obj`、`value`/`sdc`/`value_or_sdc`、`ports`/`ports_or_all_other`、`signal`/`pad`/`signal_or_pad`、`template`/`ref_name`/`file`），并严格保留数值 `0` / `0.0`。

### 3.2 推荐的 LLM ⇄ 人工协同闭环

```bash
# 1. LLM 编写或修改 spec.yaml，并执行严格门禁校验
soc_sdc lint work/soc_top_sdc.yaml --strict

# 2. 导出带样式和下拉框的 Excel 给人工审阅/签核
soc_sdc yaml2xlsx work/soc_top_sdc.yaml -o work/soc_top_sdc.xlsx

# 3. 人工在 Excel 修改完毕后，无损转回 Git YAML
soc_sdc xlsx2yaml work/soc_top_sdc.xlsx -o work/soc_top_sdc.yaml

# 4. 生成专用 Markdown 评审 Diff（支持 Spec 跨格式对比 或 编译产物目录对比）
soc_sdc diff baseline/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md
soc_sdc diff out/v1_sdc out/v2_sdc --dialect synopsys --format md -o sdc_diff.md
```

![CLI 编译与评审 Diff 终端截图](assets/cli_build_and_diff.png)

### 3.3 `soc_sdc diff` 评审能力详解

- **Spec 语义对比**（任意 `.xlsx`/`.yaml` 组合）：
  - 按业务主键（`inst_id`、`link_id`、`rule_id`、`ex_id`、`if_id`、`chip_mode`）对齐，调整行顺序不会产生误报。
  - 默认展开外部 `INCLUDE`（`cdc_rules.yaml`）与 `FILE`（`exceptions/*.sdc`），传 `--no-expand` 可仅比较外链引用。
  - 自动标记风险等级：**`HIGH`**（时钟、CDC、`CLKEN`/`EXT_HW_REQ`、例外、时钟组、I/O 预算、实例拓扑）、**`MEDIUM`**（模式/场景开关）、**`LOW`**（仅改备注/责任人说明）。
  - Markdown 输出自动生成 `High-Impact Signoff Checklist`，并对缺失 `owner`/`reason`（`SOC-L07`）与新增全局 `FP`（`SOC-L05`）给出评审提示。
- **Build 产物语义对比**（两个编译输出目录或 `manifest.yaml`）：
  - 对比切面元数据（`partition_views`、`pruned_crgs`、`pruned_clocks_by_mode`、`dynamically_downgraded_hw_reqs`、DFT `load_order`）。
  - `clock_lists/` 按集合对比（忽略时钟列表排序噪声）。
  - 对比功能 Mode、`dft/case_*.sdc`、`dft/basic_clks_*.sdc` 的精确 SDC 命令增删统计（默认忽略 Header SHA-256 注释噪声，加 `--include-comments` 可显式对比）。

---

## 4. 层次化集成工作流（`SUBSYS` → `RAW_IP` → `CHIP_TOP`）

### 第一步：构建子系统（`scope = SUBSYS`）

子系统独立维护自己的 `.xlsx` 或 `.yaml`，所有路径均写**相对本子系统根目录的路径**：

```bash
# 底层叶子子系统（例如挂在 cpu_sub 内的 core0）
soc_sdc build core0/core0_sdc.xlsx -o out/core0_sdc --strict
# -> 产出块级签核包 + out/core0_sdc/core0_handoff.yaml

# 上级子系统挂载 core0_handoff.yaml
soc_sdc build cpu_sub/cpu_sub_sdc.xlsx -o out/cpu_sub_sdc --strict
# -> 产出 cpu_sub 签核包 + out/cpu_sub_sdc/cpu_sub_handoff.yaml
```

- **Self-Only 交付原则**：`<subsys>_handoff.yaml` 只记录本层规则和直接子系统指针（相对路径自动基于 `handoff.yaml` 所在目录重算）；集成到上层时自动剥离块级 `BOUNDARY_BUDGETS` 与 `8_Clock_Groups`。

### 第二步：接入第三方 `RAW_IP`

- **自带层次变量的软核 IP**（如 `${GIC_HIER}`）：在 `2_Instances` 填 `Type = RAW_IP`、`Integration_Mode = HIER_VAR`、`Hier_Var_Name = GIC_HIER`，编译期静态替换。
- **无层次变量的顽固老 IP**：
  1. 先执行一次离线转换：
     ```bash
     soc_sdc import-raw-sdc vendor/eth_mac.sdc \
       --hier u_peri_sub/u_eth_mac \
       -o ip_sdc/eth_mac_hier.sdc
     ```
     工具采用 Tcl 括号配平分词器，安全处理总线下标（`reg[0]`）、嵌套 `[list ...]` 及 `-of_objects [get_cells ...]`，并在所有跨作用域危险指令（`get_ports`、`all_inputs`/`all_outputs`/`all_clocks`/`all_registers`、`set_input_delay`/`set_output_delay`、`set_clock_groups`、`current_instance`、`create_clock` 等）上方注入 `# FIXME_REVIEW`。
  2. 人工审签并清理所有 `# FIXME_REVIEW` 标记后入库，在 `2_Instances` 用 `Integration_Mode = DIRECT` 挂载。（若残留未清理标记或 `current_instance`，`SOC-L14` 直接阻断编译。）

### 第三步：构建全芯片顶层（`scope = CHIP_TOP`）

在 `2_Instances` 中挂接 `soc_crg` v1.2+ 清单（`CRG`）、`pinmux_gen` v1.3+ 清单（`PINMUX`）、各直属子系统 `<subsys>_handoff.yaml`（`SUBSYS`）、`HARD_MACRO`、`RAW_IP` 与可选 `EXT_DFT_SDC`：

```bash
soc_sdc lint  soc_top/soc_top_sdc.xlsx --strict
soc_sdc build soc_top/soc_top_sdc.xlsx -o out/soc_top_sdc --strict
```

---

## 5. 8-Sheet Excel 表单逐页填表指南

所有相对路径均以 `spec.xlsx`（或 `spec.yaml`）所在目录为基准解析。

### Sheet 1：`1_Overview`（必选）

上半区为全局 KV 配置表，下半区以 `# SECTION: MODE_MATRIX` 分隔。

**A. 全局配置键**

| Key | 取值类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `chip_name` | `str` | 必填 | 芯片或子系统名 |
| `scope` | `CHIP_TOP` \| `SUBSYS` | 必填 | `SUBSYS` 额外生成 `<chip>_handoff.yaml` |
| `top_module` | `str` | 必填 | RTL 顶层模块名 |
| `cdc_default_max_delay` | `float` | `20.0` | Layer 1 默认异步最大延时（ns） |
| `cdc_sync_margin` | `float` | `0.8` | 同步器总线默认裕度系数 |
| `cuts_file` | `path` | `""` | 外部 `cuts.yaml` 路径 |
| `dft_no_scan_en` | `TRUE` \| `FALSE` | `FALSE` | `TRUE` 时剥离 `dft/case_*.sdc` 中带 `# @dft_scan_en` 的行 |
| `dft_pinmux_mode_map` | `k:v,...` | `stuckat_shift:scan,...` | 5 个 CRG DFT 模式到 Pinmux `dft_modes` 键映射 |
| `dft_emit_basic_clks` | `TRUE` \| `FALSE` | `FALSE` | `TRUE` 时额外输出独立 `dft/basic_clks_<m>.sdc` |
| `scan_clk_port` | `str` | `""` | 顶层扫描时钟端口名 |
| `scan_clk_period_ns` | `float` | `20.0` | 简易 `dft_scan_clk` 周期（ns） |
| `atspeed_use_func_clks` | `TRUE` \| `FALSE` | `TRUE` | `atspeed_capture`/`mbist` 简易时钟是否包含功能根时钟 |
| `strip_internal_anchors` | `TRUE` \| `FALSE` | `TRUE` | 是否从最终 `.sdc` 中移除 `# @crg_*` 裁剪锚点注释 |

**B. `MODE_MATRIX`（`Chip_Mode | CRG_Mode | Pinmux_Scenario | Active | Description`）**
- `CRG_Mode` 必须命中 CRG 清单的 `default` 或 `modes[].name`（`SOC-L02`）。
- `Pinmux_Scenario` 必须命中 Pinmux 清单的 `scenarios` 键或 `FUNC_BASE`（`SOC-L02`）。

### Sheet 2：`2_Instances`（必选）

列：`Inst_ID | Type | Hier_Path | Parent_Inst | Manifest_or_File | Integration_Mode | Hier_Var_Name | Default_Cut | Notes`

- `Type`：`CRG` | `PINMUX` | `SUBSYS` | `HARD_MACRO` | `RAW_IP` | `EXT_DFT_SDC`。
- `Parent_Inst`：指向父 `SUBSYS` 的 `Inst_ID`，支持任意多层嵌套（`SOC-L08` 校验前缀一致性与无环）。
- `EXT_DFT_SDC` 的 `Manifest_or_File` 格式为 `<dft_mode>:<path>`（多模式用 `;` 分隔）。

### Sheet 3：`3_Macro_Clocks`（按需）

列：`Clk_Name | Inst_ID | Target_Type | Rel_Pin_or_Port | Period_ns | Duty_Pct | Domain | Mode_Scope | Cut_Scope | Notes`

- `Target_Type`：`PIN`（自动拼 `<inst_hier>/<Rel_Pin_or_Port>`）、`PORT` 或 `VIRTUAL`（计入 `SOC_VCLKS`）。
- `Cut_Scope`：默认 `ALL`；填 `ETM_ONLY` 表示仅当关联 `Inst_ID` 被裁为 `etm` 时生效（专用于补齐 ETM 反向出钟，消除 `SOC-L13`）。

### Sheet 4：`4_Links`（按需）

列：`Link_ID | Kind | Mode_Scope | View_Scope | CRG_Inst | CRG_Signal | Peer_Clk_or_Pattern | Owner | Reason`

- `CLKEN`：`Peer_Clk_or_Pattern` 填相对消费寄存器通配符（多组用 `;` 分隔），编译期输出商业 EDA 兼容的 `full_name =~ ... && is_sequential == true`（Vivado 为 `NAME =~ ... && IS_SEQUENTIAL`）四行 MCP。
- `EXT_HW_REQ`：`Peer_Clk_or_Pattern` 填外部发射时钟名或 `ASYNC`（显式豁免 `SOC-L06`）。
  - 为跨 CRG `hw_req` 预填的 `EXT_HW_REQ` 在发射方存活时静默跳过，发射方被裁为 ETM 时自动激活接管。
  - 当期 Mode 同域同步时自动跳过 `set_max_delay`，保留原生 Setup 检查。

### Sheet 5：`5_IO_Timing`（必选）

- **`SUBSYS`（`BOUNDARY_BUDGETS`）**：`Rule_ID | Direction | Ports_or_ALL_OTHER | Ref_Clock | Is_Virtual | Input_Max | Input_Min | Output_Max | Output_Min | Mode_Scope | Notes`。支持百分比（如 `60%`）或绝对 ns（保留 `0.0`）；`Ports_or_ALL_OTHER` 支持 `,`/`;`/空格分隔或 `ALL_OTHER`。
- **`CHIP_TOP`（`PAD_INTERFACES`）**：`If_ID | Signal_or_Pad | Direction | Mode_Scope | Timing_Type | Ref_Clock | Use_Vclk | Max_Delay_ns | Min_Delay_ns | Derived_Clk_Signal | Template_Name | Template_Params | Notes`。
  - `Signal_or_Pad` 支持逗号或分号分隔的 Pinmux 逻辑信号名（结合 `in_muxes` 消歧）或物理 Pad 名。
  - `Use_Vclk = TRUE` 自动在 Section 4 创建 `vclk_<Ref_Clock>`。
  - `Derived_Clk_Signal` 自动锚定真实存活 `source_pin` 并带 `-add` 发射 `create_generated_clock`。

### Sheet 6：`6_CDC`（必选）

列：`Rule_ID | Type | Mode_Scope | View_Scope | Src_Clk | Dst_Clk | Ref_or_Template_or_File | Target_Pattern | Stages | Margin | Bus_Factor | Owner | Reason`

- `GLOBAL`：按 `ref_name` 通配符全局匹配同步器单元（如 `*SYNC2FF*`）。
- `BRIDGE`：展开内置模板（`std_async_fifo`、`std_dmux_handshake`、`arm_adb400`、`axi_async_bridge`）或自定义 `.tcl`。
- `INST`：支持 `GRAY_PTR`、`DMUX_DATA`（自动先 `get_cells -quiet` 再 `get_pins -of_objects`）、`QUASI_STATIC`（省略 `-hier` 适配 Tempus）。
- `INCLUDE`：引入 Git 托管的 `cdc_rules.yaml`。

### Sheet 7：`7_Exceptions`（必选）

列：`Ex_ID | Type | Mode_Scope | Stage_Scope | View_Scope | From | Through | To | Value_or_SDC | Owner | Reason`

- `Type`：`FP`（留空 / `-hold` / `-setup`）、`MCP`（`<setup>` 或 `<setup>:<hold>`）、`CASE`（`0`/`1`，目标写 `To`）、`RAW_SDC`（支持 `${_hier}`）、`FILE`（引入 `exceptions/*.sdc`）。
- **对象前缀推断**：支持 `[` 原生表达式、显式前缀（`clk:`、`port:`、`cell:`、`pin:`、`top_cell:`、`top_pin:`）；裸未知标识符报 `SOC-L10 ERROR`。
- Section 8 所有含网表对象的例外（含单行 `FILE`/`RAW_SDC`）均自动套空集合 `if` 保护，杜绝 Tempus `TCLNL-305`。

### Sheet 8：`8_Clock_Groups`（可选）

常规流程留空由 `ClockRelations` 自动求解；仅在需要跨 Hard PHY `SYNC_MERGE` 或特殊覆写（`ASYNC`/`PHYS_EXCL`/`LOG_EXCL`）时填写，`Group_A`/`Group_B` 支持 `,` 或 `;` 分隔。

---

## 6. Git 文本规则与自定义模板

### 外部 CDC 规则（`cdc_rules.yaml`）

```yaml
rules:
  - rule_id: CDC_NPU_AXI_BRIDGE
    type: BRIDGE
    mode_scope: ALL
    view_scope: INTERFACE
    src_clk: clk_axi_fab
    dst_clk: npu_clk_npu_bus
    template: axi_async_bridge
    target_pattern: u_axi_async_bridge
    stages: 2
    margin: 0.8
    owner: lisi
    reason: 系统总线与 NPU 域间 AXI4 异步桥
```

### 外部例外文件（`exceptions/*.sdc`）

```tcl
# @id EX_NPU_CFG_01
# @mode ALL
# @stage ALL
# @view INTERNAL
# @owner zhangsan
# @reason NPU 停机时写入的静态配置寄存器
set_false_path -from [get_cells -quiet "${_hier}u_cfg_reg/static_mode_q_reg*"]
```

### 内置模板与占位符

- **CDC 模板（`tools/soc_sdc/templates/cdc/`）**：`std_async_fifo.tcl`、`std_dmux_handshake.tcl`、`arm_adb400.tcl`、`axi_async_bridge.tcl`、`example_custom_cdc.tcl`。
- **I/O 模板（`tools/soc_sdc/templates/io/`）**：`rgmii_ddr.sdc`、`spi_master.sdc`、`i2c_od.sdc`、`example_custom_io.sdc`。

| 占位符 | 适用范围 | 编译期展开值 |
| :--- | :--- | :--- |
| `${INST_HIER}` | CDC | 完整物理层次前缀（以 `/` 结尾） |
| `${SRC_CLK}`, `${DST_CLK}` | CDC | 发射/捕获时钟名 |
| `${T_SRC}`, `${T_DST}`, `${T_MIN}`, `${T_BUS}` | CDC（I/O 可用 `T_SRC`/`T_DST`） | 4 位小数精确延时（ns） |
| `${REF_CLK}`, `${VCLK}`, `${PADS}`, `${DERIVED_CLK_PAD}` | I/O | 参考时钟、虚拟时钟、映射后的 Pad 列表、随路时钟 Pad |
| `${OPT_MAX_DELAY}` | 通用 | `-ignore_clock_latency`（Synopsys/Cadence）或 `-datapath_only`（Vivado） |
| `${FILTER_SYNC_IN}`, `${FILTER_SEQ}`, `${FULL_NAME_ATTR}`, `${SIZEOF}` | 通用 | 三方言原生引脚/单元过滤、`full_name`/`NAME`、`sizeof_collection`/`llength` |
| `${<PARAM_KEY_UPPER>}` | I/O | `Template_Params` 中传入的任意 `k=v` 参数 |

---

## 7. 切面配置（`cuts.yaml`）与命令行临时覆盖

![切面裁剪流程示意图](assets/cut_pruning_flow.png)

每次 `build` 自动内置 `all_rtl`（全扁平）与 `all_etm`（全黑盒）；复杂混搭切面写入 `cuts.yaml`：

```yaml
cuts:
  all_rtl:
    default: rtl
  all_etm:
    default: etm
  tapeout_mix:
    default: rtl
    u_npu_sub: etm
    u_cpu_sub: rtl
    u_cpu_sub/u_cluster0/u_core0: etm
    u_peri_sub: ilm
```

**视图解析优先级**：精确 `abs_hier` 覆盖 → `Inst_ID` 覆盖 → `2_Instances.Default_Cut` → `cut_profile.default`。

**命令行临时切面**：

```bash
soc_sdc build soc_top_sdc.yaml -o out/soc_top \
  --cut-name adhoc_v1 \
  --cut u_isp_sub=ilm \
  --cut u_cpu_sub/u_cluster0/u_core0=etm
```

---

## 8. 商业 EDA 接入指南（PrimeTime / Tempus / Innovus / Vivado）

### Synopsys PrimeTime / Fusion Compiler

```tcl
read_sdc out/soc_top_sdc/synopsys/cuts/tapeout_mix/modes/func_turbo.sdc
source   out/soc_top_sdc/synopsys/cuts/tapeout_mix/clock_lists/turbo_clocks.tcl
source   out/soc_top_sdc/physical/stage_post_cts.tcl
source   pd_scripts/corner_ssg_0p72v_125c.tcl
```

### Cadence Tempus / Innovus Stylus MMMC

按如下顺序挂载（或交互式 `source`）：
1. `out/soc_top_sdc/cadence/cuts/<cut>/modes/func_<mode>.sdc`
2. `out/soc_top_sdc/cadence/cuts/<cut>/clock_lists/<mode>_clocks.tcl`
3. `out/soc_top_sdc/physical/stage_<pre|post>_cts.tcl` *（在 Innovus MMMC 交互模式下自动开启并恢复 `set_interactive_constraint_modes`，避免 `TCLCMD-1048`）*
4. 后端 Corner 脚本（`derate`、`pocv`、`uncertainty`、`max_transition`）。

### AMD Vivado

Vivado 需以 unmanaged 模式加载（支持空集合 `if {[llength ...] > 0}` 保护）：

```tcl
read_xdc -unmanaged out/soc_top_sdc/vivado/cuts/all_rtl/modes/func_turbo.sdc
source              out/soc_top_sdc/vivado/cuts/all_rtl/clock_lists/turbo_clocks.tcl
source              out/soc_top_sdc/physical/stage_post_cts.tcl
```

### DFT 5 模式加载顺序

每个 `(cut, dialect)` 均输出 5 个零时钟底座（`stuckat_shift`、`stuckat_capture`、`atspeed_shift`、`atspeed_capture`、`mbist`），按 `manifest.yaml` 中 `load_order` 顺序加载：

```tcl
# 1. 零时钟 Pinmux + 裁剪后 CRG Case 底座
read_sdc out/soc_top_sdc/synopsys/cuts/tapeout_mix/dft/case_stuckat_shift.sdc
# 2. 外部 DFT 团队时钟脚本（EXT_DFT_SDC）或可选 dft/basic_clks_<m>.sdc
read_sdc ext_dft/tessent_stuckat_shift.sdc
```

---

## 9. 真实网表签核自检脚本

在门级网表与静态 SDC 读入后，一键 `source` 对应自检脚本以防 `-quiet` 路径失效：

```tcl
source out/soc_top_sdc/audit/pt_tempus_self_check_tapeout_mix_turbo.tcl
```

脚本自动适配 **PrimeTime**、**Tempus Stylus（25.13+）** 与 **Tempus Legacy**：
1. **空集合逐条核验**：逐条检查 `EXT_HW_REQ`、`CLKEN`、`GLOBAL`/`BRIDGE`/`INST` CDC 及 `7_Exceptions`，任一命中为 0 即报 `ERROR [SOC-AUDIT-EMPTY]` 并以非零失败。
2. **例外覆盖审计**：PT 执行 `report_exceptions -ignored`，Tempus Stylus 执行 `report_path_exceptions`，Tempus Legacy 执行 `report_exceptions -redundant`。
3. **时序完备性检查**：执行 `check_timing -verbose`。

---

## 10. 输出目录结构

```text
out/<chip>_sdc/
├── manifest.yaml                                  # MMMC/DMSA 总索引（Schema v2.0）
├── <chip>_handoff.yaml                            # 仅 scope=SUBSYS 时生成
├── synopsys/                                      # cadence/ 与 vivado/ 完全对称
│   └── cuts/
│       ├── all_rtl/
│       │   ├── modes/func_<mode>.sdc
│       │   ├── dft/case_<5_dft_modes>.sdc         # 开启开关时另附 basic_clks_<m>.sdc
│       │   └── clock_lists/<mode>_clocks.tcl
│       ├── all_etm/
│       └── <custom_cut>/
├── cadence/
├── vivado/
├── physical/
│   ├── stage_pre_cts.tcl
│   ├── stage_post_cts.tcl
│   └── corner_template.tcl
└── audit/
    ├── signoff_audit_report.md
    └── pt_tempus_self_check_<cut>_<mode>.tcl
```

---

## 11. 静态门禁规则（`SOC-L01` – `SOC-L15`）与排错

| 规则 | 默认 | `--strict` | 触发原因与修复方式 |
| :--- | :---: | :---: | :--- |
| **`SOC-L01`** | `ERROR` | `ERROR` | 同 Mode 下时钟名重复定义。修改时钟名或拆分为互斥 Mode。 |
| **`SOC-L02`** | `ERROR` | `ERROR` | `CRG_Mode` 或 `Pinmux_Scenario` 在上游清单中不存在。核对清单键名拼写。 |
| **`SOC-L03`** | `ERROR` | `ERROR` | `5_IO_Timing` 信号在当前 `Pinmux_Scenario` 未映射、被 `in_muxes` 阻断，或含非法 Tcl 元字符（`;`/`$`/`{`/`}`/`"`）。 |
| **`SOC-L04`** | `ERROR` | `ERROR` | `SYS_SYNC` 衍生 I/O 时钟找不到存活真实 `source_pin`、引用了 `VIRTUAL` 时钟或与时钟 Pad 自指。 |
| **`SOC-L05`** | `ERROR` | `ERROR` | 无 `-hold` 的全局 `set_false_path` 覆盖了 Layer 2 CDC 或 `CLKEN` MCP。收窄路径或加 `-hold`。 |
| **`SOC-L06`** | `ERROR`/`WARN` | `ERROR` | CRG 信号不存在（`ERROR`）；重复绑定同块 `resolved_in_crg: true`（`WARN`）；未绑定 `resolved_in_crg: false` 或 ETM 降级 `HW_REQ`（`WARN`，`--strict` 升 `ERROR`）。 |
| **`SOC-L07`** | `WARN` | `ERROR` | `4_Links`、`6_CDC` 或 `7_Exceptions` 缺少 `Owner` 或 `Reason`。 |
| **`SOC-L08`** | `ERROR` | `ERROR` | 子系统层次环、缺失 `Parent_Inst`、`Hier_Path` 前缀不匹配或 `RAW_IP` 文件缺失。 |
| **`SOC-L09`** | `WARN` | `WARN` | 同步路径跨不同电压域（兼容单块 `voltage_mv` 与多块 `sub_modes.<cid>.voltage_mv`）。 |
| **`SOC-L10`** | `ERROR` | `ERROR` | `7_Exceptions` 无前缀裸标识符既非已知时钟又无 `/`（补 `cell:`/`pin:`/`clk:`/`port:` 前缀），或 `6_CDC` 引用未知时钟。 |
| **`SOC-L11`** | `INFO` | `INFO` | 同根分域内部 CDC 合法放行提示。 |
| **`SOC-L12`** | `ERROR` | `ERROR` | 企图在 `soc_sdc` 将 CRG 的 `EXPAND` 多时钟口连入另一颗独立 CRG（需收口在 `soc_crg` 拼装）。 |
| **`SOC-L13`** | `ERROR` | `ERROR` | **ETM 反向出钟**：被裁 CRG 经非共享根时钟驱动存活 CRG。在 `3_Macro_Clocks` 添加 `Cut_Scope = ETM_ONLY` 边界时钟。 |
| **`SOC-L14`** | `ERROR` | `ERROR` | 挂载的 `RAW_IP`（`DIRECT`）或外部 `exceptions/*.sdc` 残留 `current_instance` 或 `# FIXME_REVIEW`。 |
| **`SOC-L15`** | `ERROR` | `ERROR` | 产出静态 `.sdc` 检测到运行时残留（`proc `、`::SOC_`、`::CRG_`、`$_view`、`current_instance`）、端口列表分号泄漏或未剥离的 `# @crg_*` 锚点。 |
