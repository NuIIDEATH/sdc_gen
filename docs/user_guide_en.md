# `soc_sdc` v2.0 User Guide

<p>
  <strong>English</strong> · <a href="user_guide_zh.md">简体中文</a> ·
  <a href="../README.md">README</a> · <a href="dev_guide_en.md">Developer Guide</a>
</p>

This manual covers day-to-day usage of `soc_sdc` v2.0 for SoC front-end, STA, DFT, and physical design engineers—as well as LLM-assisted constraint authoring and PR review workflows.

---

## Table of Contents

1. [Installation & Requirements](#1-installation--requirements)
2. [CLI Command Reference](#2-cli-command-reference)
3. [LLM-Friendly `spec.yaml`, Conversion & Review Diff](#3-llm-friendly-specyaml-conversion--review-diff)
4. [Hierarchical Workflow (`SUBSYS` → `RAW_IP` → `CHIP_TOP`)](#4-hierarchical-workflow-subsys--raw_ip--chip_top)
5. [8-Sheet Excel Specification Reference](#5-8-sheet-excel-specification-reference)
6. [Git-Managed Text Rules & Templates](#6-git-managed-text-rules--templates)
7. [Cut Profiles (`cuts.yaml`) & Ad-Hoc CLI Overrides](#7-cut-profiles-cutsyaml--ad-hoc-cli-overrides)
8. [Commercial EDA Integration (PrimeTime, Tempus, Innovus, Vivado)](#8-commercial-eda-integration-primetime-tempus-innovus-vivado)
9. [Gate-Level Netlist Signoff Self-Check](#9-gate-level-netlist-signoff-self-check)
10. [Output Directory Layout](#10-output-directory-layout)
11. [Static Linter Rules (`SOC-L01` – `SOC-L15`) & Troubleshooting](#11-static-linter-rules-soc-l01--soc-l15--troubleshooting)

---

## 1. Installation & Requirements

- **Python**: `>= 3.10`
- **Dependencies**: `openpyxl >= 3.1`, `pyyaml >= 6.0`
- **Optional**: `tclsh` (for running the local safe-interpreter sandbox verifier and pytest suite)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

soc_sdc --version
# soc_sdc 2.0.0
```

Or with `uv`:

```bash
uv sync
uv run soc_sdc --version
```

---

## 2. CLI Command Reference

`soc_sdc` provides seven subcommands:

| Command | Description | Exit Code |
| :--- | :--- | :---: |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <out>` | Creates a starter 8-sheet Excel workbook or `spec.yaml` (format inferred from extension when `--format` is omitted), plus companion `cuts.yaml` (`chip_top`), `cdc_rules.yaml`, and `exceptions/README_example.sdc`. | `0` |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut-name <name> --cut <hier>=<view> ...]` | Compiles the full 3-dialect (`synopsys/`, `cadence/`, `vivado/`) static constraint package across all cuts, functional modes, and 5 DFT modes, plus `manifest.yaml`, `<subsys>_handoff.yaml` (for `SUBSYS`), `physical/`, and `audit/`. | `0` / `1` on ERROR |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut-name <name> --cut <hier>=<view> ...]` | Runs `SOC-L01`–`SOC-L15` static checks without leaving build artifacts on disk. Ideal for CI/CD PR gates. | `0` / `1` on ERROR |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | Converts `spec.yaml` into a styled, dropdown-validated 8-sheet Excel workbook. Preserves `INCLUDE`/`FILE` rows by default (`--inline` expands them). | `0` |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | Exports an 8-sheet Excel workbook into canonical `spec.yaml` (lossless by default). | `0` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <report>] [--no-expand] [--dialect synopsys\|cadence\|vivado\|all] [--include-comments] [--exit-code]` | Semantic signoff review diff comparing two specs (`.xlsx`/`.yaml` in any combination) or two compiled build directories (`manifest.yaml`). | `0` (`1` with `--exit-code` if diffs exist) |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <inst_hier> -o <out.sdc>` | Offline converter for legacy vendor `.sdc` files without a hierarchy variable. Prefixes `get_pins`/`get_cells`/`get_nets` (including nested `[list ...]`) and flags dangerous commands with `# FIXME_REVIEW`. | `0` |

### Common Build & Lint Flags

- `--strict`: Escalates `WARN` rules—unmapped `EXT_HW_REQ` (`SOC-L06`) and missing `Owner`/`Reason` (`SOC-L07`)—to `ERROR`.
- `--cut-name <name>`: Names an ad-hoc CLI cut profile (defaults to `"cli_cut"` when `--cut` is passed alone).
- `--cut <hier>=<rtl|ilm|etm>`: Repeatable partition override matching either full hierarchy path or `Inst_ID`.

---

## 3. LLM-Friendly `spec.yaml`, Conversion & Review Diff

![Excel 8-Sheet and YAML Preview](assets/excel_8sheet_preview.png)

### 3.1 Authoring Directly in `spec.yaml` (Schema v2.0)

`spec.yaml` maps 1:1 to the 8-sheet Excel workbook and is accepted natively by `soc_sdc build`, `soc_sdc lint`, `soc_sdc yaml2xlsx`, and `soc_sdc diff`.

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
    description: Peak signoff mode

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
    reason: Debug APB multicycle enable path

pad_interfaces: # Use 'boundary_budgets' instead when overview.scope == SUBSYS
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
    reason: DDR async FIFO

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
    reason: Slow bus 4-cycle multicycle path

clock_groups: []
```

> **LLM Ergonomics**: `parse_yaml_spec` accepts common aliases (`type`/`inst_type`/`rule_type`/`ex_type`, `from`/`from_obj`, `to`/`to_obj`, `value`/`sdc`/`value_or_sdc`, `ports`/`ports_or_all_other`, `signal`/`pad`/`signal_or_pad`, `template`/`ref_name`/`file`/`ref_or_template_or_file`) and preserves numeric `0` / `0.0` verbatim.

### 3.2 Recommended LLM ↔ Human Signoff Loop

```bash
# 1. LLM authors or updates spec.yaml and verifies with strict lint
soc_sdc lint work/soc_top_sdc.yaml --strict

# 2. Export styled 8-sheet Excel for human / management review
soc_sdc yaml2xlsx work/soc_top_sdc.yaml -o work/soc_top_sdc.xlsx

# 3. After human edits Excel, sync back to Git YAML losslessly
soc_sdc xlsx2yaml work/soc_top_sdc.xlsx -o work/soc_top_sdc.yaml

# 4. Generate a PR-ready Markdown review diff (Spec vs Spec or Build vs Build)
soc_sdc diff baseline/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md
soc_sdc diff out/v1_sdc out/v2_sdc --dialect synopsys --format md -o sdc_diff.md
```

![CLI Build and Review Diff Screenshot](assets/cli_build_and_diff.png)

### 3.3 Understanding `soc_sdc diff`

- **Spec Diff** (`.xlsx`/`.yaml` in any pair):
  - Matches rows by logical primary key (`inst_id`, `link_id`, `rule_id`, `ex_id`, `if_id`, `chip_mode`)—reordering rows never causes false diffs.
  - Expands external `INCLUDE` (`cdc_rules.yaml`) and `FILE` (`exceptions/*.sdc`) by default (pass `--no-expand` to compare only references).
  - Tags every change with impact severity: **`HIGH`** (clocks, CDC, `CLKEN`/`EXT_HW_REQ`, exceptions, clock groups, I/O budgets, instances), **`MEDIUM`** (modes/scenarios), **`LOW`** (`notes`/`description`/`owner`/`reason` only).
  - Emits automatic signoff review hints for missing `owner`/`reason` (`SOC-L07`) and newly added full `FP` rules (`SOC-L05`).
- **Build Diff** (two build output directories or `manifest.yaml` files):
  - Diffs Cut metadata (`partition_views`, `pruned_crgs`, `pruned_clocks_by_mode`, `dynamically_downgraded_hw_reqs`, DFT `load_order`).
  - Diffs `clock_lists/` as clock sets per variable (ignoring pure ordering changes).
  - Diffs functional modes, `dft/case_*.sdc`, and `dft/basic_clks_*.sdc` with per-command counts (`create_clock`, `set_max_delay`, `set_false_path`, etc.) while ignoring SHA-256 header comments (pass `--include-comments` to include them).
- **CI Integration**: Pass `--exit-code` to return exit code `1` whenever semantic differences exist, or `--format json` for automated review bots.

---

## 4. Hierarchical Workflow (`SUBSYS` → `RAW_IP` → `CHIP_TOP`)

### Step 1: Build Subsystems (`scope = SUBSYS`)

Each subsystem owns its local workbook/YAML with `scope: SUBSYS`. Author paths **relative to the subsystem root**:

```bash
# Leaf subsystem (nested inside cpu_sub)
soc_sdc build core0/core0_sdc.xlsx -o out/core0_sdc --strict
# -> Produces standalone block SDCs + out/core0_sdc/core0_handoff.yaml

# Parent subsystem mounting core0_handoff.yaml
soc_sdc build cpu_sub/cpu_sub_sdc.xlsx -o out/cpu_sub_sdc --strict
# -> Produces standalone cpu_sub SDCs + out/cpu_sub_sdc/cpu_sub_handoff.yaml
```

- **Self-Only Guarantee**: `<subsys>_handoff.yaml` exports only that layer's rules (`CLKEN`, `EXT_HW_REQ`, `CDC`, `Exceptions`, `HARD_MACRO`, `RAW_IP`, `Macro_Clocks`) and direct child handoff paths (automatically rebased relative to the handoff YAML's directory).
- Standalone `BOUNDARY_BUDGETS` and `8_Clock_Groups` are automatically stripped when integrated into a parent.

### Step 2: Onboard Legacy Third-Party `RAW_IP` SDCs

- **IP with hierarchy variable** (e.g., `${GIC_HIER}`): add to `2_Instances` with `Type = RAW_IP`, `Integration_Mode = HIER_VAR`, `Hier_Var_Name = GIC_HIER`.
- **Legacy vendor `.sdc` without hierarchy variable**:
  1. Run the offline prefix injector once:
     ```bash
     soc_sdc import-raw-sdc vendor/eth_mac.sdc \
       --hier u_peri_sub/u_eth_mac \
       -o ip_sdc/eth_mac_hier.sdc
     ```
     `import-raw-sdc` uses a balanced Tcl tokenizer that safely handles bus brackets (`reg[0]`), nested `[list ...]`, and nested `-of_objects [get_cells ...]`, and inserts `# FIXME_REVIEW [<reason>]` above cross-scope commands (`get_ports`, `all_inputs`, `all_outputs`, `all_clocks`, `all_registers`, `set_input_delay`, `set_output_delay`, `set_driving_cell`, `set_load`, `set_clock_groups`, `current_instance`, `foreach_in_collection`, `create_clock`).
  2. Manually review and clean every `# FIXME_REVIEW` item, delete the markers, commit to Git, and reference the file with `Integration_Mode = DIRECT`. (`SOC-L14` blocks compilation if any `# FIXME_REVIEW` or `current_instance` remains.)

### Step 3: Build Chip-Top (`scope = CHIP_TOP`)

Point `2_Instances` at the stitched `soc_crg` v1.2+ manifest (`CRG`), `pinmux_gen` v1.3+ manifest (`PINMUX`), direct subsystem handoffs (`SUBSYS`), `HARD_MACRO`s, `RAW_IP`s, and optional `EXT_DFT_SDC` files:

```bash
soc_sdc lint  soc_top/soc_top_sdc.xlsx --strict
soc_sdc build soc_top/soc_top_sdc.xlsx -o out/soc_top_sdc --strict
```

---

## 5. 8-Sheet Excel Specification Reference

All relative paths in Excel (or YAML) are resolved relative to the spec file's directory.

### Sheet 1: `1_Overview` (Required)

Two sections separated by a blank row and `# SECTION: MODE_MATRIX`.

**A. Global Configuration (`Key | Value | Description`)**

| Key | Values | Default | Description |
| :--- | :--- | :--- | :--- |
| `chip_name` | `str` | Required | Chip or subsystem name (used in `manifest.yaml` and `<chip>_handoff.yaml`). |
| `scope` | `CHIP_TOP` \| `SUBSYS` | Required | `SUBSYS` emits block package + handoff YAML; `CHIP_TOP` emits multi-cut chip package. |
| `top_module` | `str` | Required | RTL top module name recorded in headers and audit reports. |
| `cdc_default_max_delay` | `float` | `20.0` | Layer 1 default async ceiling (ns). |
| `cdc_sync_margin` | `float` | `0.8` | Default synchronizer bus margin factor for `6_CDC`. |
| `cuts_file` | `path` | `""` | Optional external `cuts.yaml` path. |
| `dft_no_scan_en` | `TRUE` \| `FALSE` | `FALSE` | Strips lines tagged `# @dft_scan_en` from `dft/case_*.sdc`. |
| `dft_pinmux_mode_map` | `k:v,...` | `stuckat_shift:scan,...` | Maps each of the 5 CRG DFT modes to a Pinmux `dft_modes` key. |
| `dft_emit_basic_clks` | `TRUE` \| `FALSE` | `FALSE` | Emits isolated `dft/basic_clks_<m>.sdc` alongside zero-clock `dft/case_<m>.sdc`. |
| `scan_clk_port` | `str` | `""` | Top scan clock port (required when `dft_emit_basic_clks = TRUE`). |
| `scan_clk_period_ns` | `float` | `20.0` | Period (ns) of `dft_scan_clk` in `basic_clks_<m>.sdc`. |
| `atspeed_use_func_clks` | `TRUE` \| `FALSE` | `TRUE` | Includes surviving functional root clocks in `atspeed_capture` & `mbist` `basic_clks`. |
| `strip_internal_anchors` | `TRUE` \| `FALSE` | `TRUE` | Removes `# @crg_*_begin/end` pruning comments from emitted SDCs. |

**B. `MODE_MATRIX` (`Chip_Mode | CRG_Mode | Pinmux_Scenario | Active | Description`)**
- `CRG_Mode` must match `default` or a `modes[].name` in the CRG manifest (`SOC-L02`).
- `Pinmux_Scenario` (`CHIP_TOP`) must match a key in Pinmux `scenarios` or `FUNC_BASE` (`SOC-L02`).
- Set `Active = FALSE` to temporarily disable a mode.

### Sheet 2: `2_Instances` (Required)

Columns: `Inst_ID | Type | Hier_Path | Parent_Inst | Manifest_or_File | Integration_Mode | Hier_Var_Name | Default_Cut | Notes`

- `Type`: `CRG` | `PINMUX` | `SUBSYS` | `HARD_MACRO` | `RAW_IP` | `EXT_DFT_SDC`.
- `Parent_Inst`: points to parent `SUBSYS` `Inst_ID` for arbitrary multi-level nesting (`SOC-L08` validates prefix nesting & acyclicity).
- `Manifest_or_File` for `EXT_DFT_SDC`: `<dft_mode>:<path>` (semicolon-separated for multiple modes, e.g., `stuckat_shift:ext_dft/s.sdc;mbist:ext_dft/m.sdc`).
- `Default_Cut`: `rtl` | `ilm` | `etm` (used when not overridden by `cuts.yaml` or `--cut`).

### Sheet 3: `3_Macro_Clocks` (Optional)

Columns: `Clk_Name | Inst_ID | Target_Type | Rel_Pin_or_Port | Period_ns | Duty_Pct | Domain | Mode_Scope | Cut_Scope | Notes`

- `Target_Type`: `PIN` (`<inst_hier>/<Rel_Pin_or_Port>`), `PORT` (`[get_ports ...]`), or `VIRTUAL` (recorded in `SOC_VCLKS`).
- `Mode_Scope`: `ALL` or comma-separated modes (supports multiple rows per clock with disjoint mode periods).
- `Cut_Scope`: `ALL` (default) or `ETM_ONLY` (emitted only when `Inst_ID` is pruned to `etm`—used to clear `SOC-L13` ETM reverse clock-out).

### Sheet 4: `4_Links` (Optional)

Columns: `Link_ID | Kind | Mode_Scope | View_Scope | CRG_Inst | CRG_Signal | Peer_Clk_or_Pattern | Owner | Reason`

- `Kind = CLKEN`: `Peer_Clk_or_Pattern` takes relative consumer register path(s) separated by `;` (e.g., `u_apb_regs/*; u_uart/*`). Emits real-EDA-safe `full_name =~ ... && is_sequential == true` (`NAME =~ ... && IS_SEQUENTIAL` in Vivado) 4-line multicycle paths.
- `Kind = EXT_HW_REQ`: `Peer_Clk_or_Pattern` takes the external launch clock name or `ASYNC` (explicit waiver for `SOC-L06`).
  - Pre-authored cross-CRG `EXT_HW_REQ` rows are **silently skipped** while the launching CRG is alive (CRG's `@crg_hw_req_cross` handles it) and **auto-activated** whenever the launching CRG is pruned to ETM.
  - Same-domain modes automatically skip `set_max_delay` to preserve native synchronous setup.

### Sheet 5: `5_IO_Timing` (Required)

- **When `scope = SUBSYS` (`BOUNDARY_BUDGETS`)**: `Rule_ID | Direction | Ports_or_ALL_OTHER | Ref_Clock | Is_Virtual | Input_Max | Input_Min | Output_Max | Output_Min | Mode_Scope | Notes`.
  - Accepts percentages (e.g., `60%` of `Ref_Clock` period) or absolute ns (`0.0` preserved).
  - `Ports_or_ALL_OTHER` accepts comma-, semicolon-, or space-separated port names, or `ALL_OTHER` (auto-excludes clocks, resets, and explicit ports).
- **When `scope = CHIP_TOP` (`PAD_INTERFACES`)**: `If_ID | Signal_or_Pad | Direction | Mode_Scope | Timing_Type | Ref_Clock | Use_Vclk | Max_Delay_ns | Min_Delay_ns | Derived_Clk_Signal | Template_Name | Template_Params | Notes`.
  - `Signal_or_Pad` accepts comma- or semicolon-separated Pinmux logical signal names (resolved via `scenario_selections` + `in_muxes`) or direct physical pad names.
  - `Use_Vclk = TRUE` creates `vclk_<Ref_Clock>` in Section 4 (same period/domain as `Ref_Clock`).
  - `Derived_Clk_Signal` emits `create_generated_clock ... -master_clock [get_clocks <ref>] -divide_by 1 -add [get_ports <pad>]` in Section 5 anchored to a real surviving `source_pin` (`SOC-L04`).

### Sheet 6: `6_CDC` (Required)

Columns: `Rule_ID | Type | Mode_Scope | View_Scope | Src_Clk | Dst_Clk | Ref_or_Template_or_File | Target_Pattern | Stages | Margin | Bus_Factor | Owner | Reason`

- `GLOBAL`: Matches synchronizer library cells by `ref_name` wildcard (e.g., `*SYNC2FF*`).
- `BRIDGE`: Expands a built-in template (`std_async_fifo`, `std_dmux_handshake`, `arm_adb400`, `axi_async_bridge`) or custom `.tcl` path at `Target_Pattern`.
- `INST`: Custom instance rule (`GRAY_PTR`, `DMUX_DATA`, or `QUASI_STATIC`). `DMUX_DATA`/`GRAY_PTR` query `[get_cells -quiet ...]` followed by `[get_pins -quiet -of_objects ... -filter <sync_in>]`; `QUASI_STATIC` omits `-hier` for Tempus compatibility.
- `INCLUDE`: Loads an external `cdc_rules.yaml` (see Section 6).

### Sheet 7: `7_Exceptions` (Required)

Columns: `Ex_ID | Type | Mode_Scope | Stage_Scope | View_Scope | From | Through | To | Value_or_SDC | Owner | Reason`

- `Type`: `FP` (`""`, `-hold`, or `-setup`), `MCP` (`<setup>` or `<setup>:<hold>`), `CASE` (`0`/`1`, target in `To`), `RAW_SDC` (single line with `${_hier}`), `FILE` (path to `exceptions/*.sdc`).
- **Smart Object Inference (`From`/`Through`/`To`)**:
  - Starts with `[` → native Tcl expression (`${_hier}` substituted).
  - Explicit prefixes: `clk:`, `port:`, `cell:`, `pin:`, `top_cell:`, `top_pin:`.
  - Unprefixed: surviving clock name → `get_clocks`; contains `/` → `get_cells` (`_reg`/`_reg*`) or `get_pins`; bare unknown token → **`SOC-L10 ERROR`**.
- Every netlist target in Section 8 (including single-line `FILE`/`RAW_SDC` exceptions) is automatically wrapped in a non-empty collection guard so Tempus never fails with `TCLNL-305`.

### Sheet 8: `8_Clock_Groups` (Optional)

Leave empty in normal flows; `ClockRelations` computes all groups automatically. Use only for cross-PHY `SYNC_MERGE` or special overrides (`ASYNC`, `PHYS_EXCL`, `LOG_EXCL`). `Group_A`/`Group_B` accept comma- or semicolon-separated `dom:<domain>` or clock names.

---

## 6. Git-Managed Text Rules & Templates

### External CDC Rules (`cdc_rules.yaml`)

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
    reason: AXI4 async bridge between sys fabric and NPU domain
```

### External Exceptions (`exceptions/*.sdc`)

```tcl
# @id EX_NPU_CFG_01
# @mode ALL
# @stage ALL
# @view INTERNAL
# @owner zhangsan
# @reason Static CSR configuration written only when NPU engine is halted
set_false_path -from [get_cells -quiet "${_hier}u_cfg_reg/static_mode_q_reg*"]
```

### Built-In Templates & Placeholders

- **CDC (`tools/soc_sdc/templates/cdc/`)**: `std_async_fifo.tcl`, `std_dmux_handshake.tcl`, `arm_adb400.tcl`, `axi_async_bridge.tcl`, `example_custom_cdc.tcl`.
- **I/O (`tools/soc_sdc/templates/io/`)**: `rgmii_ddr.sdc`, `spi_master.sdc`, `i2c_od.sdc`, `example_custom_io.sdc`.

| Placeholder | Available In | Resolved Literal |
| :--- | :--- | :--- |
| `${INST_HIER}` | CDC | Resolved full instance hierarchy prefix (ends with `/`) |
| `${SRC_CLK}`, `${DST_CLK}` | CDC | Launch and capture clock names |
| `${T_SRC}`, `${T_DST}`, `${T_MIN}`, `${T_BUS}` | CDC (`T_SRC`/`T_DST` in I/O) | Exact 4-decimal ns budgets |
| `${REF_CLK}`, `${VCLK}`, `${PADS}`, `${DERIVED_CLK_PAD}` | I/O | Reference clock, virtual clock, resolved pad list, derived clock pad |
| `${OPT_MAX_DELAY}` | Both | `-ignore_clock_latency` (Synopsys/Cadence) or `-datapath_only` (Vivado) |
| `${FILTER_SYNC_IN}`, `${FILTER_SEQ}`, `${FULL_NAME_ATTR}`, `${SIZEOF}` | Both | Dialect-native pin/cell filters, `full_name`/`NAME`, and `sizeof_collection`/`llength` |
| `${<PARAM_KEY_UPPER>}` | I/O | Any `k=v` entry from `Template_Params` |

---

## 7. Cut Profiles (`cuts.yaml`) & Ad-Hoc CLI Overrides

![Cut Profile Pruning Flow](assets/cut_pruning_flow.png)

Every build automatically includes `all_rtl` (flat) and `all_etm` (all direct subsystems black-box). Add custom mixed-depth profiles in `cuts.yaml`:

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

**View Resolution Precedence**: exact `abs_hier` override → `Inst_ID` override → `2_Instances.Default_Cut` (unless forced by `all_rtl`/`all_etm`) → `cut_profile.default`.

**Ad-Hoc CLI Cut**:

```bash
soc_sdc build soc_top_sdc.yaml -o out/soc_top \
  --cut-name adhoc_v1 \
  --cut u_isp_sub=ilm \
  --cut u_cpu_sub/u_cluster0/u_core0=etm
```

---

## 8. Commercial EDA Integration (PrimeTime, Tempus, Innovus, Vivado)

### Synopsys PrimeTime / Fusion Compiler

```tcl
read_sdc out/soc_top_sdc/synopsys/cuts/tapeout_mix/modes/func_turbo.sdc
source   out/soc_top_sdc/synopsys/cuts/tapeout_mix/clock_lists/turbo_clocks.tcl
source   out/soc_top_sdc/physical/stage_post_cts.tcl
source   pd_scripts/corner_ssg_0p72v_125c.tcl
```

### Cadence Tempus / Innovus Stylus MMMC

In your MMMC view definition (or interactive Innovus session after `init_design`):
1. `out/soc_top_sdc/cadence/cuts/<cut>/modes/func_<mode>.sdc`
2. `out/soc_top_sdc/cadence/cuts/<cut>/clock_lists/<mode>_clocks.tcl`
3. `out/soc_top_sdc/physical/stage_<pre|post>_cts.tcl` *(automatically enables and restores `set_interactive_constraint_modes` when sourced interactively in Innovus MMMC mode, preventing `TCLCMD-1048`)*
4. Backend corner constraints (`derate`, `pocv`, `uncertainty`, `max_transition`).

### AMD Vivado

Load Vivado files in unmanaged mode (required for empty-collection `if {[llength ...] > 0}` guards):

```tcl
read_xdc -unmanaged out/soc_top_sdc/vivado/cuts/all_rtl/modes/func_turbo.sdc
source              out/soc_top_sdc/vivado/cuts/all_rtl/clock_lists/turbo_clocks.tcl
source              out/soc_top_sdc/physical/stage_post_cts.tcl
```

### DFT 5-Mode Load Order

For each `(cut, dialect)`, `soc_sdc` emits five zero-clock case bases (`stuckat_shift`, `stuckat_capture`, `atspeed_shift`, `atspeed_capture`, `mbist`). Load in the order specified in `manifest.yaml` under `cuts.<cut>.dialects.<dialect>.dft_modes.<m>.load_order`:

```tcl
# 1. Zero-clock Pinmux + pruned CRG case base
read_sdc out/soc_top_sdc/synopsys/cuts/tapeout_mix/dft/case_stuckat_shift.sdc
# 2. External DFT clock/ATPG SDC (EXT_DFT_SDC) OR optional dft/basic_clks_<m>.sdc
read_sdc ext_dft/tessent_stuckat_shift.sdc
```

---

## 9. Gate-Level Netlist Signoff Self-Check

Because Section 7 and Section 8 guard `-quiet` queries so `read_sdc` stays clean across synthesis/pruning, run the generated self-check script on your final gate-level netlist:

```tcl
source out/soc_top_sdc/audit/pt_tempus_self_check_tapeout_mix_turbo.tcl
```

The script automatically adapts to **PrimeTime**, **Tempus Stylus (25.13+)**, and **Tempus Legacy**:
1. **Empty-Collection Audit**: Evaluates every `EXT_HW_REQ`, `CLKEN`, `GLOBAL`/`BRIDGE`/`INST` CDC, and `7_Exceptions` query against the live netlist; any zero-hit query emits `ERROR [SOC-AUDIT-EMPTY] <Rule_ID>` and fails.
2. **Exception Shadowing Audit**: Runs `report_exceptions -ignored` (PrimeTime), `report_path_exceptions` (Tempus Stylus), or `report_exceptions -redundant` (Tempus Legacy).
3. **Timing Completeness Summary**: Runs `check_timing -verbose`.

---

## 10. Output Directory Layout

```text
out/<chip>_sdc/
├── manifest.yaml                                  # MMMC/DMSA master index (Schema v2.0)
├── <chip>_handoff.yaml                            # Emitted when scope = SUBSYS
├── synopsys/                                      # cadence/ and vivado/ are fully symmetric
│   └── cuts/
│       ├── all_rtl/
│       │   ├── modes/func_<mode>.sdc
│       │   ├── dft/case_<5_dft_modes>.sdc         # + basic_clks_<m>.sdc if enabled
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

## 11. Static Linter Rules (`SOC-L01` – `SOC-L15`) & Troubleshooting

| Code | Default | `--strict` | Meaning & Fix |
| :--- | :---: | :---: | :--- |
| **`SOC-L01`** | `ERROR` | `ERROR` | Duplicate clock name within the same mode. Rename or scope rows to disjoint modes. |
| **`SOC-L02`** | `ERROR` | `ERROR` | `CRG_Mode` or `Pinmux_Scenario` missing from upstream manifest. Check spelling against manifest keys. |
| **`SOC-L03`** | `ERROR` | `ERROR` | `5_IO_Timing` signal unmapped in active `Pinmux_Scenario`, blocked by `in_muxes`, or contains forbidden Tcl metacharacters (`;`, `$`, `{`, `}`, `"`). |
| **`SOC-L04`** | `ERROR` | `ERROR` | `SYS_SYNC` derived I/O clock lacks a surviving real `source_pin`, uses a `VIRTUAL` ref clock, or self-references the clock pad. |
| **`SOC-L05`** | `ERROR` | `ERROR` | Global non-hold `set_false_path` shadows a Layer 2 CDC or `CLKEN` MCP. Narrow the path or add `-hold`. |
| **`SOC-L06`** | `ERROR`/`WARN` | `ERROR` | Missing CRG `CLKEN`/`EXT_HW_REQ` signal (`ERROR`); duplicate same-CRG `resolved_in_crg: true` (`WARN`); unbound `resolved_in_crg: false` or ETM-downgraded `HW_REQ` (`WARN`, `ERROR` under `--strict`). |
| **`SOC-L07`** | `WARN` | `ERROR` | Missing `Owner` or `Reason` on `4_Links`, `6_CDC`, or `7_Exceptions`. |
| **`SOC-L08`** | `ERROR` | `ERROR` | Subsystem hierarchy cycle, missing `Parent_Inst`, mismatched `Hier_Path` prefix, or missing `RAW_IP` file. |
| **`SOC-L09`** | `WARN` | `WARN` | Synchronous path crossing different voltage domains (`voltage_mv` / `sub_modes.<cid>.voltage_mv`). |
| **`SOC-L10`** | `ERROR` | `ERROR` | Bare unknown token in `7_Exceptions` `From`/`Through`/`To` (add explicit `cell:`/`pin:`/`clk:`/`port:` prefix) or unknown clock in `6_CDC`. |
| **`SOC-L11`** | `INFO` | `INFO` | Same-root split-domain internal CDC explicitly recognized and allowed. |
| **`SOC-L12`** | `ERROR` | `ERROR` | Attempt to wire an `EXPAND` multi-clock CRG output into another independent CRG in `soc_sdc` (stitch inside `soc_crg` instead). |
| **`SOC-L13`** | `ERROR` | `ERROR` | **ETM Reverse Clock-Out**: a pruned CRG drives a surviving CRG via a non-shared clock (`is_shared_root == false`). Add a `3_Macro_Clocks` replacement clock with `Cut_Scope = ETM_ONLY`. |
| **`SOC-L14`** | `ERROR` | `ERROR` | Mounted `RAW_IP` (`DIRECT`) or external `exceptions/*.sdc` contains `current_instance` or unresolved `# FIXME_REVIEW`. |
| **`SOC-L15`** | `ERROR` | `ERROR` | Emitted static `.sdc` contains forbidden runtime tokens (`proc `, `::SOC_`, `::CRG_`, `$_view`, `current_instance`), leaked `;` in port list, or unstripped `# @crg_*` anchors. |
