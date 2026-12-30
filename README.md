# `soc_sdc` v2.0 — Compile-Time Static Multi-Dialect SoC SDC Compiler

`soc_sdc` is a pure-Python **compile-time static SDC compiler** for SoC and subsystem timing signoff. It consumes structured 8-sheet Excel specifications, Git-managed text rules, upstream `soc_crg` (v1.2+) and `pinmux_gen` (v1.3+) manifests, and self-only subsystem handoffs to emit deterministic, flat, zero-runtime-Tcl timing constraints for **Synopsys (PrimeTime / Fusion Compiler)**, **Cadence (Tempus / Innovus)**, and **AMD Vivado (XDC)** in a single build.

---

## Table of Contents

1. [Why `soc_sdc` v2.0? (Design Philosophy)](#1-why-soc_sdc-v20-design-philosophy)
2. [Architecture & Core Mechanisms](#2-architecture--core-mechanisms)
   - [2.1 Compilation Pipeline](#21-compilation-pipeline)
   - [2.2 Four Integration Iron Laws](#22-four-integration-iron-laws)
   - [2.3 Self-Only Subsystem Handoff & Any-Depth Cut Engine](#23-self-only-subsystem-handoff--any-depth-cut-engine)
   - [2.4 Strict 9-Section Static Mode SDC Layout](#24-strict-9-section-static-mode-sdc-layout)
   - [2.5 Three-Dialect Static Rendering Matrix](#25-three-dialect-static-rendering-matrix)
3. [Installation & Requirements](#3-installation--requirements)
4. [Quick Start](#4-quick-start)
5. [Detailed Usage Guide](#5-detailed-usage-guide)
   - [5.1 CLI Command Reference](#51-cli-command-reference)
   - [5.2 LLM-Friendly YAML Spec, Bidirectional Conversion & Review Diff](#52-llm-friendly-yaml-spec-bidirectional-conversion--review-diff)
   - [5.3 End-to-End Hierarchical Workflow (SUBSYS, RAW_IP, CHIP_TOP)](#53-end-to-end-hierarchical-workflow-subsys-raw_ip-chip_top)
   - [5.4 Authoring the 8-Sheet Excel Specification](#54-authoring-the-8-sheet-excel-specification)
   - [5.5 Authoring Git-Managed Text Rules & Custom Templates](#55-authoring-git-managed-text-rules--custom-templates)
   - [5.6 Cut Profiles (`cuts.yaml`) & Ad-Hoc CLI Overrides](#56-cut-profiles-cutsyaml--ad-hoc-cli-overrides)
   - [5.7 Consuming Outputs in PrimeTime, Tempus, and Vivado](#57-consuming-outputs-in-primetime-tempus-and-vivado)
   - [5.8 Running Real-Netlist Signoff Self-Check](#58-running-real-netlist-signoff-self-check)
6. [Output Directory Layout & `manifest.yaml` v2.0](#6-output-directory-layout--manifestyaml-v20)
7. [Static Linter Rules (`SOC-L01` – `SOC-L15`)](#7-static-linter-rules-soc-l01--soc-l15)
8. [Testing & Verification](#8-testing--verification)

---

## 1. Why `soc_sdc` v2.0? (Design Philosophy)

Traditional SoC SDC flows often rely on sprawling runtime Tcl frameworks: dynamic `proc` helpers, shared global arrays (`::SOC_*`, `::CRG_*`), `switch`/`foreach` mode routers, and `current_instance` scoping. Those patterns break across STA tools, obscure signoff diffs, cause subtle exception-ordering bugs (especially with Vivado XDC and Layer 1 vs. Layer 2 CDC), and fail catastrophically when physical design mixes flat RTL, ILMs, and black-box ETMs.

`soc_sdc` v2.0 eliminates runtime Tcl complexity completely by moving **all** resolution into Python at compile time:

- **Zero Runtime Logic**: Generated `.sdc` files contain **zero** `proc` definitions, **zero** `::SOC_*` / `::CRG_*` global arrays, **zero** `switch`/`foreach` mode dispatchers, and **zero** `current_instance` calls. Every path, period, and clock list is resolved to a static literal.
- **One Build, Three Dialects**: A single `soc_sdc build` emits complete, symmetric `synopsys/`, `cadence/`, and `vivado/` trees automatically—no `--dialect` flag required.
- **Dual-Track Authoring (Excel + Git Text)**: Structured topology, modes, macro clocks, and I/O tables live in an 8-sheet Excel workbook with dropdown validations, while complex CDC rules (`cdc_rules.yaml`), block exceptions (`exceptions/*.sdc`), and partition cut profiles (`cuts.yaml`) live in plain Git text files for clean PR reviews and `git blame`.
- **Hierarchy-Safe & Cut-Aware**: Subsystems export **Self-Only** handoff files (`<subsys>_handoff.yaml`). At chip-top, the Cut Engine prunes RTL, ILM, and ETM partitions to arbitrary nesting depth, cleanly strips dead CRG instances and dead clocks, re-emits surviving shared roots, and dynamically downgrades cross-CRG `HW_REQ` paths whose launcher was pruned to ETM.
- **Clean Front-End / Back-End Boundary**: Front-end owns functional/DFT clock topology, CDC, I/O budgets, and exceptions. Back-end PD/STA owns corner-specific derates, POCV/AOCV, slew, and uncertainty—assisted by deterministic `clock_lists/` symbol tables and virtual-clock-safe `physical/stage_*.tcl` skeletons.

---

## 2. Architecture & Core Mechanisms

### 2.1 Compilation Pipeline

```text
[8-Sheet Excel Spec] + [Git Text Rules: cuts.yaml / cdc_rules.yaml / exceptions/*.sdc]
    + [soc_crg v1.2+ Static 3-Dialect Artifacts & Manifest]
    + [pinmux_gen v1.3+ Static SDC & Manifest]
    + [Subsystem Self-Only <subsys>_handoff.yaml (arbitrary nesting)]
                                    |
                                    v
        +-------------------------------------------------------+
        |         soc_sdc v2.0 Pure-Python Static Compiler      |
        +-------------------------------------------------------+
        | 1. Loader:    8-Sheet Excel + Git YAML/SDC + Upstream |
        | 2. Upstream:  Manifest conservation check & stripping |
        | 3. CutEngine: Physical tree DFS + 4-anchor CRG pruner |
        | 4. Pinmux:    Logical signal -> physical Pad resolver |
        | 5. Solver:    Pure-Python 3-bucket ClockRelations     |
        | 6. Linter:    SOC-L01 .. SOC-L15 static signoff gate  |
        | 7. Emitter:   3-dialect static 9-section + 5 DFT modes|
        | 8. Handoff:   clock_lists/ + physical/ + audit/       |
        +-------------------------------------------------------+
                                    |
                                    v
  manifest.yaml + <subsys>_handoff.yaml (SUBSYS)
  + synopsys/ + cadence/ + vivado/  (Cut x Mode + 5 DFT modes + clock_lists)
  + physical/ (pre-CTS / post-CTS / corner template)
  + audit/    (signoff_audit_report.md + pt_tempus_self_check_*.tcl)
```

### 2.2 Four Integration Iron Laws

Enforced statically by the Linter during every `build` and `lint`:

1. **Multi-CRG Stitching Belongs in `soc_crg`**: Inter-CRG clock wiring (including cross-CRG `EXPAND` multi-clock fanout and wave stitching) is compiled inside `soc_crg`. `soc_sdc` rejects wiring an `EXPAND` multi-clock output from one independent CRG into another (`SOC-L12`).
2. **`soc_crg` Is the Single Source of Truth (SSOT) for Clocks & Frequencies**: `soc_sdc` inherits clock names, waveforms, domains, and per-mode periods directly from the CRG manifest without renaming or overriding frequencies. On load, `soc_sdc` verifies the manifest conservation invariant:
   ```text
   union(inst_clocks[c]) U external_boundary_clocks U {s.clock in shared_root_clocks} == union(domains[d])
   ```
3. **`HW_REQ` Primarily in `soc_crg`; `CLKEN` Owned by `soc_sdc`**:
   - Internal and cross-CRG `HW_REQ` paths launched inside the CRG container are absorbed by `soc_crg` (`resolved_in_crg: true`).
   - `soc_sdc` (`4_Links` `EXT_HW_REQ`) covers only external/unabsorbed `HW_REQ` (`resolved_in_crg: false`) and cross-CRG `HW_REQ` dynamically downgraded when the launch CRG is pruned into an ETM partition. Vector synchronizers are expanded with exact single-bit `gen_sync_bit[<bit_index>]` and `data_pin_suffixes` (never wildcarding `d_async[*]`).
   - `CLKEN` consumer registers live inside functional IPs, so `CLKEN` multicycle bindings are authored once in `4_Links` (at subsystem or top level) and consume `clken_pin`, `clken_ratios`, and `clken_parent_clocks` directly from the CRG manifest.
4. **Physical Corner Parameters Belong to Backend PD/STA**: `soc_sdc` outputs clean clock lists (`SOC_ALL_CLKS`, `SOC_REAL_CLKS`, `SOC_VCLKS`, `SOC_DOM_*`), virtual-clock-safe `stage_pre_cts.tcl` / `stage_post_cts.tcl`, and an annotated `corner_template.tcl` rather than hardcoding corner-dependent derate/uncertainty tables.

### 2.3 Self-Only Subsystem Handoff & Any-Depth Cut Engine

- **Self-Only Handoff**: Building a `scope=SUBSYS` project produces both a standalone block signoff package and `<subsys>_handoff.yaml` (schema v2.0). The handoff stores **only that layer's** relative rules (`CLKEN`, `EXT_HW_REQ`, `CDC`, `Exceptions`, `HARD_MACRO`, `RAW_IP`, `Macro_Clocks`) and pointers to direct child subsystem handoffs. Standalone `BOUNDARY_BUDGETS` and `8_Clock_Groups` are automatically ignored when integrated into a parent.
- **Physical Tree DFS**: For each Cut Profile (`all_rtl`, `all_etm`, or custom cuts in `cuts.yaml` / `--cut`):
  - `rtl`: includes `INTERNAL + INTERFACE` rules and recurses into child subsystems.
  - `ilm`: includes `INTERFACE` rules only and stops recursion.
  - `etm`: records partition hierarchy in `etm_partitions`, drops internal rules and `RAW_IP`s, keeps only `Cut_Scope in {ALL, ETM_ONLY}` boundary clocks, and stops recursion.
- **Four-Anchor CRG State Machine & Two-Bucket Split**:
  1. `# @crg_inst_begin <crg_id> <rel_hier>` … `# @crg_inst_end <crg_id>`: dropped entirely if `<crg_id>` lies inside `etm_partitions`; otherwise split into **Bucket A (`crg_body_lines`)** for Section 3 (clocks/cases/resets) and **Bucket B (`crg_l2_cdc_lines`)** for Section 7 (internal synchronizers/shadow buses strictly after Section 6 Clock Groups & Layer 1). Supports nested single-block `# @crg_ext_root` blocks.
  2. `# @crg_ext_root_begin <port>` … `# @crg_ext_root_end`: preserved in Section 3 for Partial Stitch external boundary clocks.
  3. `# @crg_shared_root_begin <clock>` … `# @crg_shared_root_end`: if any pin belongs to a pruned CRG:
     - When zero consumers survive, the block is dropped and `<clock>` is added to `pruned_clks`.
     - When `target_kind` is `port` or `macro_pin` and at least one consumer CRG survives, the original `create_clock` block is preserved verbatim.
     - When `target_kind` is `crg_pins` and at least one consumer survives, the raw block is dropped and cleanly re-emitted as a literal `create_clock` over surviving pins using Manifest v1.2's self-contained `period_ns` and `duty_cycle` (no regex patching).
  4. `# @crg_hw_req_cross_begin <dst_crg> <src_crg> <port>` … `# @crg_hw_req_cross_end`: dropped if `dst_crg` is pruned; if only `src_crg` is pruned, dropped and registered in `dynamically_downgraded_hw_reqs` so a pre-authored `EXT_HW_REQ` in `4_Links` automatically activates; if both survive, placed in Section 7 (`crg_l2_cdc_lines`).
- **ETM Reverse Clock-Out Protection (`SOC-L13`)**: If a pruned CRG drives a surviving CRG via a non-shared clock (`is_shared_root == false`), compilation fails with `SOC-L13` unless a boundary replacement clock is declared in `3_Macro_Clocks` (typically with `Cut_Scope = ETM_ONLY`).
- **Pure-Python 3-Bucket `ClockRelations` Solver**: Recomputes global `set_clock_groups` and Layer 1 async pairs purely from surviving clocks—zero empty groups, zero dead clocks, and zero accidental cuts across exclusive clock branches.

### 2.4 Strict 9-Section Static Mode SDC Layout

Every functional mode file `<dialect>/cuts/<cut>/modes/func_<mode>.sdc` follows this exact deterministic order:

| Section | Content | Key Guarantee |
| :--- | :--- | :--- |
| **1. Header & Provenance** | Tool version, Spec/CRG/Pinmux SHA-256, Cut views, Mode mapping | Vivado files with `if` guards include `# Load with: read_xdc -unmanaged <file>` |
| **2. Pinmux Case & Exceptions** | Flattened `scenarios/<sc>.sdc` & `exceptions.sdc` | Zero `${_pmx_*}` variable leftovers; `in_muxes` disambiguation |
| **3. Surviving CRG Core & `RAW_IP`** | Surviving `crg_body_lines`, re-emitted shared roots, inlined `RAW_IP`s | Pruned CRGs completely absent; L2 CDC moved to Section 7 |
| **4. Hard Macro & Virtual Clocks** | `3_Macro_Clocks` + `vclk_<Ref_Clock>`, `vclk_async_io`, `vclk_async_rst` | Created before Section 6 so virtual clocks participate in domain solving |
| **5. Derived I/O Clocks** | `SYS_SYNC` source-synchronous output `create_generated_clock` | `-source` anchored to surviving real `source_pin` (never self-referencing) |
| **6. Global Clock Groups & Layer 1** | Static `-physically_exclusive` / `-logically_exclusive` / `-asynchronous` + L1 `set_max_delay` | Pure Python 3-bucket solver; Vivado omits `-asynchronous -allow_paths` |
| **7. Layer 2 CDC & `CLKEN` MCP** | 7.1 `crg_l2_cdc_lines`, 7.2 `EXT_HW_REQ`, 7.3 `GLOBAL`/`BRIDGE`/`INST`, 7.4 `CLKEN` | Strictly after Section 6 so L2 `set_max_delay` overrides L1 |
| **8. Exceptions** | Filtered subsystem exceptions followed by top exceptions | Top overrides subsystem; every line carries `# @id / @owner / @reason` |
| **9. I/O Delays & Top Async Resets** | `PAD_INTERFACES` (Chip-Top) or `BOUNDARY_BUDGETS` (Subsys) + parent-owned resets | Pinmux logical signals resolved to exact physical pads per Scenario |

### 2.5 Three-Dialect Static Rendering Matrix

| Construct | `synopsys` (PT / DC / FC) | `cadence` (Tempus / Innovus) | `vivado` (Vivado XDC) |
| :--- | :--- | :--- | :--- |
| **CRG Source** | `dialects.synopsys` | `dialects.cadence` | `dialects.vivado` |
| **Layer 1 Async Groups** | `set_clock_groups -asynchronous -allow_paths ...` | Same as Synopsys | **Omitted** (Vivado lacks `-allow_paths`; async groups would mask `set_max_delay`) |
| **Layer 1/2 Max Delay Flag** | `-ignore_clock_latency` | `-ignore_clock_latency` | `-datapath_only` |
| **Async Hold False Path** | `set_false_path -hold ...` | Same as Synopsys | **Omitted** (implicit with `-datapath_only`) |
| **Sync D-Pin Filter** | `pin_direction == in && is_clock_pin == false` | `direction == in && is_clock == false` | `DIRECTION == IN && !IS_CLOCK` |
| **Global Sync `ref_name`** | `ref_name =~ <pat>` | `ref_name =~ <pat>` | `REF_NAME =~ <pat>` |
| **Sequential Cell Filter** | `is_sequential == true` | `is_sequential == true` | `IS_SEQUENTIAL` |
| **Empty-Collection Guard** | `[sizeof_collection $col] > 0` | `[sizeof_collection $col] > 0` | `[llength $col] > 0` |
| **Collection Difference** | `[remove_from_collection $a $b]` | `[remove_from_collection $a $b]` | `[filter $a {NAME != ...}]` |

---

## 3. Installation & Requirements

- **Python**: `>= 3.10`
- **Dependencies**: `openpyxl >= 3.1`, `pyyaml >= 6.0`
- **Optional**: `tclsh` (for running the `verifier.py` static Tcl sandbox and test suite)

Install in editable mode with `pip` or `uv`:

```bash
# Using pip in a virtual environment
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Or using uv
uv sync

# Verify installation
soc_sdc --version
# -> soc_sdc 2.0.0
```

---

## 4. Quick Start

### Option A: Initialize a Fresh Project Template

```bash
# Create a CHIP_TOP 8-sheet Excel spec + cuts.yaml + cdc_rules.yaml + exceptions/
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx

# Or create a SUBSYS template
soc_sdc init-template --scope subsys -o work/cpu_sub_sdc.xlsx
```

### Option B: Run the Built-In Demo & Full Live SoC Simulation

```bash
# 1. Minimal end-to-end demo (synthetic CRG + Pinmux + nested subsys + cuts)
python examples/build_examples.py

# 2. Full realistic multi-tool SoC simulation (real soc_crg 5-CRG x 4-mode + real pinmux_gen 29-pad ASIC)
python examples/real_soc_sim/run_real_soc_sim.py
```

### Option C: Lint and Build an Existing Specification

```bash
# CI PR gate (static checks only, no output artifacts kept)
soc_sdc lint examples/v2_demo/soc_top_sdc.xlsx --strict

# Full 3-dialect static build across all cuts and modes
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc_sdc --strict
```

---

## 5. Detailed Usage Guide

### 5.1 CLI Command Reference

`soc_sdc` provides seven subcommands:

| Command | Purpose | Exit Code |
| :--- | :--- | :--- |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <spec>` | Generates a starter 8-sheet Excel workbook or LLM-friendly `spec.yaml` (format auto-inferred from extension) plus companion `cuts.yaml` (`chip_top`), `cdc_rules.yaml`, and `exceptions/README_example.sdc`. | `0` |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut-name <name> --cut <hier>=<view> ...]` | Runs full static compilation from either `.xlsx` or `.yaml`/`.yml` across all Cut Profiles, functional modes, 5 DFT modes, and all 3 dialects (`synopsys`, `cadence`, `vivado`). | `0` if 0 `ERROR`s; `1` if any `ERROR` |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut-name <name> --cut <hier>=<view> ...]` | Compiles in a temporary directory and prints all `SOC-L01`–`SOC-L15` diagnostics plus an `ERROR / WARN / INFO` summary. Ideal for CI/CD PR gates. | `0` if 0 `ERROR`s; `1` if any `ERROR` |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | Converts an LLM/Git `spec.yaml` into a styled, dropdown-validated 8-sheet Excel workbook (`--inline` expands external `INCLUDE`/`FILE` rules). | `0` |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | Exports an 8-sheet Excel workbook into canonical `spec.yaml` (lossless by default, preserving `INCLUDE`/`FILE` references). | `0` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <file>] [--no-expand] [--dialect synopsys\|cadence\|vivado\|all] [--exit-code]` | Dedicated semantic signoff diff comparing any pair of specs (`.xlsx` vs `.xlsx`, `.yaml` vs `.yaml`, `.xlsx` vs `.yaml`) **or** two compiled build output directories. | `0` (or `1` with `--exit-code` if diffs exist) |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <inst_hier> -o <out.sdc>` | Offline converter for legacy third-party `.sdc` files without a hierarchy variable. Prefixes `get_pins`/`get_cells`/`get_nets` with `<inst_hier>/` and inserts `# FIXME_REVIEW [<reason>]` above dangerous cross-scope commands. | `0` |

**Common Flags (`build` & `lint`)**:
- `--strict`: Escalates signoff `WARN` findings—specifically unmapped `EXT_HW_REQ` (`SOC-L06`) and missing `Owner`/`Reason` metadata (`SOC-L07`)—to `ERROR`.
- `--cut-name <name>`: Name of an ad-hoc cut profile injected from CLI (defaults to `"cli_cut"` when `--cut` is passed without `--cut-name`).
- `--cut <hier>=<rtl|ilm|etm>`: Repeatable partition override (matches full hierarchy path or `Inst_ID`).

---

### 5.2 LLM-Friendly YAML Spec, Bidirectional Conversion & Review Diff

`soc_sdc` supports a canonical **`spec.yaml` (Schema v2.0)** intermediate format as a first-class input alongside Excel, making it straightforward for LLMs and Git PR workflows to author, convert, and review constraints:

```bash
# 1. Generate a YAML template for an LLM or Git-first workflow
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. Build and lint directly from YAML (identical output to Excel)
soc_sdc lint  work/soc_top_sdc.yaml --strict
soc_sdc build work/soc_top_sdc.yaml -o out/soc_top_sdc --strict

# 3. Lossless roundtrip between YAML and styled 8-sheet Excel for human signoff
soc_sdc yaml2xlsx work/soc_top_sdc.yaml -o work/soc_top_sdc.xlsx
soc_sdc xlsx2yaml work/soc_top_sdc.xlsx -o work/soc_top_sdc_reviewed.yaml

# 4. Dedicated semantic review diff (Spec vs Spec across .xlsx/.yaml, or Build vs Build)
soc_sdc diff baseline/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md
soc_sdc diff out/v1_sdc out/v2_sdc --dialect synopsys --format md -o sdc_diff.md
```

**What `soc_sdc diff` Gives Reviewers**:
- **Cross-format & Key-Aligned**: Compare `.xlsx` vs `.yaml` directly; items are matched by logical ID (`inst_id`, `link_id`, `rule_id`, `ex_id`, `if_id`), so row reordering never creates false diffs.
- **Signoff Impact Classification**: Automatically tags every change as **`HIGH`** (clocks, CDC, `CLKEN`/`EXT_HW_REQ`, `FP`/`MCP`/`CASE`, clock groups, I/O budgets), **`MEDIUM`** (modes/scenarios), or **`LOW`** (notes/descriptions), and emits a Markdown signoff checklist (`## High-Impact Signoff Checklist`).
- **Automated Review Hints**: Flags newly added/modified `Links`/`CDC`/`Exceptions` missing `owner`/`reason` (`SOC-L07`) and full `FP` rules needing `SOC-L05` overlap verification.
- **Build-Level Semantic Diff**: Compares two compiled output directories across cuts, pruned CRGs/clocks, `clock_lists/` (set-based, order-insensitive), and exact SDC command deltas (`create_clock`, `set_max_delay`, `set_false_path`, etc.) while ignoring provenance header SHA noise.

---

### 5.3 End-to-End Hierarchical Workflow (SUBSYS, RAW_IP, CHIP_TOP)

A typical multi-team SoC signoff flow works bottom-up in three stages:

#### Stage 1: Build Subsystems (`scope = SUBSYS`)

Each subsystem owner maintains a local 8-sheet workbook (`cpu_sub_sdc.xlsx`, `core0_sdc.xlsx`, `npu_sub_sdc.xlsx`, etc.) with `scope = SUBSYS` in `1_Overview`.

- Declare only **this subsystem's** local `HARD_MACRO`, `RAW_IP`, child `SUBSYS` (pointing to child `<child>_handoff.yaml`), `3_Macro_Clocks`, `4_Links` (`CLKEN` / `EXT_HW_REQ`), `6_CDC`, `7_Exceptions`, and standalone `5_IO_Timing` (`BOUNDARY_BUDGETS`).
- All hierarchy paths inside `4_Links`, `6_CDC`, and `7_Exceptions` are written **relative to the subsystem root** (e.g., `u_cluster0/u_dbg_apb/*`).
- Run `soc_sdc build`:

```bash
# 1. Leaf subsystem first (nested inside cpu_sub)
soc_sdc build core0/core0_sdc.xlsx -o out/core0_sdc --strict
# -> Produces standalone block SDCs AND out/core0_sdc/core0_handoff.yaml

# 2. Parent subsystem referencing core0_handoff.yaml
soc_sdc build cpu_sub/cpu_sub_sdc.xlsx -o out/cpu_sub_sdc --strict
# -> Produces standalone cpu_sub SDCs AND out/cpu_sub_sdc/cpu_sub_handoff.yaml
```

> **Path Rebase Guarantee**: When `<subsys>_handoff.yaml` is generated, relative paths to `RAW_IP` SDCs and child handoffs are automatically rebased relative to the handoff YAML's directory, so the top-level build can live anywhere on disk.

#### Stage 2: Onboard Legacy Third-Party `RAW_IP` SDCs

For a soft IP that already uses a hierarchy variable (e.g., `${GIC_HIER}`):
- Add it in `2_Instances` with `Type = RAW_IP`, `Integration_Mode = HIER_VAR`, and `Hier_Var_Name = GIC_HIER`. `soc_sdc` substitutes `${GIC_HIER}` and `$GIC_HIER` with the resolved literal path at compile time.

For a legacy vendor `.sdc` with hardcoded block-relative paths (no hierarchy variable):
1. Run the offline importer once:
   ```bash
   soc_sdc import-raw-sdc vendor/eth_mac.sdc \
     --hier u_peri_sub/u_eth_mac \
     -o ip_sdc/eth_mac_hier.sdc
   ```
2. Open `ip_sdc/eth_mac_hier.sdc` and review every `# FIXME_REVIEW [<reason>]` marker. The importer automatically flags dangerous commands:
   `get_ports`, `all_inputs`, `all_outputs`, `all_clocks`, `all_registers`, `set_input_delay`, `set_output_delay`, `set_driving_cell`, `set_load`, `set_clock_groups`, `current_instance`, `foreach_in_collection`, and `create_clock`.
3. Remove or rewrite the flagged statements, delete each `# FIXME_REVIEW` comment once signed off, commit to Git, and reference `ip_sdc/eth_mac_hier.sdc` in `2_Instances` with `Integration_Mode = DIRECT`.
   *(If any `# FIXME_REVIEW` or `current_instance` remains, `SOC-L14` blocks compilation with an `ERROR`.)*

#### Stage 3: Build Chip-Top (`scope = CHIP_TOP`)

At chip-top, point `2_Instances` at:
- The stitched `soc_crg` v1.2+ manifest (`Type = CRG`),
- The `pinmux_gen` v1.3+ manifest (`Type = PINMUX`),
- Each direct subsystem's `<subsys>_handoff.yaml` (`Type = SUBSYS`),
- Top-level `HARD_MACRO`s (DDR/PCIe/USB PHYs), `RAW_IP`s, and optional external DFT clock files (`Type = EXT_DFT_SDC`).

```bash
# Lint first (PR gate)
soc_sdc lint soc_top/soc_top_sdc.xlsx --strict

# Build all cuts x modes x 5 DFT modes x 3 dialects
soc_sdc build soc_top/soc_top_sdc.xlsx -o out/soc_top_sdc --strict
```

---

### 5.4 Authoring the 8-Sheet Excel Specification

All file paths written in Excel are resolved relative to the directory containing `spec.xlsx`.

#### Sheet 1: `1_Overview` (Required)

Contains two tables separated by a blank row and the marker `# SECTION: MODE_MATRIX`.

**A. Global Configuration (`Key | Value | Description`)**

| Key | Type / Values | Default | Description |
| :--- | :--- | :--- | :--- |
| `chip_name` | `str` | Required | Chip or subsystem identifier (used in `manifest.yaml` and `<chip>_handoff.yaml`). |
| `scope` | `CHIP_TOP` \| `SUBSYS` | Required | `SUBSYS` emits standalone block package + handoff YAML; `CHIP_TOP` emits multi-cut chip package. |
| `top_module` | `str` | Required | RTL top module name recorded in provenance headers and audit reports. |
| `cdc_default_max_delay` | `float` | `20.0` | Layer 1 default asynchronous `set_max_delay` ceiling (ns). |
| `cdc_sync_margin` | `float` | `0.8` | Default synchronizer bus margin factor for `6_CDC`. |
| `cuts_file` | `path` | `""` | Optional path to `cuts.yaml` (relative to `spec.xlsx`). |
| `dft_no_scan_en` | `TRUE` \| `FALSE` | `FALSE` | When `TRUE`, strips every `set_case_analysis` line tagged with `# @dft_scan_en` from `dft/case_*.sdc`. |
| `dft_pinmux_mode_map` | `k:v,...` | `stuckat_shift:scan,...` | Maps each of the 5 CRG DFT modes to a key in Pinmux `artifacts.sdc.dft_modes`. |
| `dft_emit_basic_clks` | `TRUE` \| `FALSE` | `FALSE` | When `TRUE`, emits isolated `dft/basic_clks_<m>.sdc` alongside zero-clock `dft/case_<m>.sdc`. |
| `scan_clk_port` | `str` | `""` | Top scan clock port name (required if `dft_emit_basic_clks = TRUE`). |
| `scan_clk_period_ns` | `float` | `20.0` | Period (ns) of `dft_scan_clk` in `basic_clks_<m>.sdc`. |
| `atspeed_use_func_clks` | `TRUE` \| `FALSE` | `TRUE` | Includes surviving functional root clocks in `basic_clks_atspeed_capture.sdc` and `basic_clks_mbist.sdc`. |
| `strip_internal_anchors` | `TRUE` \| `FALSE` | `TRUE` | Removes `# @crg_*_begin/end` pruning markers from emitted `.sdc` files. |

**B. `MODE_MATRIX` (`Chip_Mode | CRG_Mode | Pinmux_Scenario | Active | Description`)**

| Column | Required | Notes |
| :--- | :--- | :--- |
| `Chip_Mode` | Yes | Functional mode name (e.g., `LP`, `MID`, `NOM`, `TURBO`). Emits `modes/func_<lower>.sdc`. |
| `CRG_Mode` | Yes | Must match `default` or an entry in CRG manifest `modes[].name` (`SOC-L02`). |
| `Pinmux_Scenario` | `CHIP_TOP` | Must match a key in Pinmux `scenarios` or `FUNC_BASE` (`SOC-L02`). |
| `Active` | Yes | Set `FALSE` to skip a mode without deleting its row. |
| `Description` | No | Copied into Section 1 header and audit report. |

---

#### Sheet 2: `2_Instances` (Required)

| Column | Values / Notes |
| :--- | :--- |
| `Inst_ID` | Globally unique instance identifier (e.g., `top_crg_wrap`, `pinmux`, `cpu_sub`, `ddr_phy`). |
| `Type` | `CRG` \| `PINMUX` \| `SUBSYS` \| `HARD_MACRO` \| `RAW_IP` \| `EXT_DFT_SDC` |
| `Hier_Path` | Full hierarchy path relative to current top (no leading/trailing `/`; empty if mounted at top root or `EXT_DFT_SDC`). |
| `Parent_Inst` | Optional parent `SUBSYS` `Inst_ID` for multi-level nesting (`SOC-L08` verifies prefix consistency and acyclicity). |
| `Manifest_or_File` | `CRG`/`PINMUX`: manifest YAML; `SUBSYS`: `<subsys>_handoff.yaml`; `RAW_IP`: `.sdc`; `EXT_DFT_SDC`: `<dft_mode>:<path>` (semicolon-separated for multiple modes, e.g., `stuckat_shift:dft/s.sdc;mbist:dft/m.sdc`); `HARD_MACRO`: empty. |
| `Integration_Mode` | `MANIFEST` (`CRG`/`PINMUX`/`SUBSYS`), `HIER_VAR` or `DIRECT` (`RAW_IP`). |
| `Hier_Var_Name` | Required when `Integration_Mode = HIER_VAR` (e.g., `IP_HIER` replaces `${IP_HIER}` and `$IP_HIER`). |
| `Default_Cut` | Optional `rtl` \| `ilm` \| `etm` for `SUBSYS` when not overridden by `cuts.yaml` or `--cut`. |

---

#### Sheet 3: `3_Macro_Clocks` (Optional)

Declares Hard PHY clocks (DDR/PCIe/MIPI/USB), analog PLL outputs, ETM reverse clock-out boundaries, and standalone virtual clocks.

| Column | Values / Notes |
| :--- | :--- |
| `Clk_Name` | Unique clock name within any active mode (`SOC-L01`). |
| `Inst_ID` | Associated instance from `2_Instances` (required when `Target_Type = PIN`). |
| `Target_Type` | `PIN` (builds `<inst_hier>/<Rel_Pin_or_Port>`), `PORT` (`[get_ports ...]`), or `VIRTUAL` (added to `SOC_VCLKS`). |
| `Rel_Pin_or_Port` | Pin path relative to `Inst_ID` (for `PIN`) or top port name (for `PORT`). |
| `Period_ns` / `Duty_Pct` | Period in ns (`> 0`), duty cycle percentage (default `50.0`). |
| `Domain` | Async clock domain name (merged into global `ClockRelations`; reusing an existing CRG domain name makes them synchronous). |
| `Mode_Scope` | `ALL` or comma-separated `Chip_Mode` list (allows per-mode frequency rows for the same clock name). |
| `Cut_Scope` | `ALL` (default) or `ETM_ONLY` (emitted **only** when `Inst_ID` is pruned to `etm`—used to satisfy `SOC-L13` for ETM reverse clock-out). |

---

#### Sheet 4: `4_Links` (Optional)

Binds consumer-side `CLKEN` registers and external/ETM-downgraded `EXT_HW_REQ` paths.

| Column | Values / Notes |
| :--- | :--- |
| `Link_ID` | Unique ID (tracked in `signoff_audit_report.md` and `pt_tempus_self_check_*.tcl`). |
| `Kind` | `CLKEN` or `EXT_HW_REQ`. |
| `Mode_Scope` / `View_Scope` | Mode filter (`ALL` or list) and cut visibility (`INTERNAL` \| `INTERFACE`). |
| `CRG_Inst` / `CRG_Signal` | `CRG` instance ID and exact `clken_outputs[].port` or `hw_req_inputs[].port` from CRG manifest (`SOC-L06`). |
| `Peer_Clk_or_Pattern` | • `CLKEN`: relative register pattern(s) separated by `;` (e.g., `u_apb_regs/*`).<br>• `EXT_HW_REQ`: external launch clock name (e.g., `ddr_dfi_clk`), or `ASYNC` to explicitly waive `SOC-L06`. |
| `Owner` / `Reason` | Signoff metadata (mandatory under `--strict`, checked by `SOC-L07`). |

**Smart Cross-CRG `EXT_HW_REQ` Behavior**:
- Pre-author an `EXT_HW_REQ` row for a cross-CRG `hw_req` (`src_crg_id != crg_id`, `resolved_in_crg: true`) if the launching subsystem may be cut to ETM in some cuts:
  - In `all_rtl` (launcher alive): CRG's `# @crg_hw_req_cross` stays active and `soc_sdc` **silently skips** the fallback row (no duplicate warning).
  - In `tapeout_mix` (launcher pruned to `etm`, receiver alive): `# @crg_hw_req_cross` is removed and the pre-authored `EXT_HW_REQ` row **automatically activates**.
- Authoring `EXT_HW_REQ` for a **same-CRG** `resolved_in_crg: true` signal triggers `SOC-L06 WARN` and is skipped.
- If the active mode makes `(src_clk, dst_clk)` synchronous (same domain), `soc_sdc` emits a comment and retains native synchronous setup instead of overwriting it with `set_max_delay`.

---

#### Sheet 5: `5_IO_Timing` (Required)

Uses one of two schemas depending on `1_Overview.scope`:

**A. `scope = SUBSYS` (`BOUNDARY_BUDGETS`)**
- Columns: `Rule_ID | Direction (IN|OUT|INOUT) | Ports_or_ALL_OTHER | Ref_Clock | Is_Virtual | Input_Max | Input_Min | Output_Max | Output_Min | Mode_Scope | Notes`
- Delay values accept **percentages** (e.g., `60%` computes `0.60 * period(Ref_Clock)` per mode) or **absolute floats in ns** (e.g., `1.5`, `0.0`).
- Keyword `ALL_OTHER` automatically excludes all clock ports, reset ports, and ports already matched by explicit rules.

**B. `scope = CHIP_TOP` (`PAD_INTERFACES`)**
- Columns: `If_ID | Signal_or_Pad | Direction | Mode_Scope | Timing_Type (ASYNC|SYS_SYNC|TEMPLATE) | Ref_Clock | Use_Vclk | Max_Delay_ns | Min_Delay_ns | Derived_Clk_Signal | Template_Name | Template_Params | Notes`
- **Pinmux Resolution**: `Signal_or_Pad` accepts logical signal names (recommended) or direct physical pad names (comma- or semicolon-separated). For each mode's `Pinmux_Scenario`, `soc_sdc` resolves the logical signal via `scenario_selections.<sc>.pads` and disambiguates multi-source inputs via `in_muxes` (`SOC-L03` fails if unmapped or mux-blocked).
- **`Use_Vclk = TRUE`**: Automatically creates `vclk_<Ref_Clock>` in Section 4 with the same period, duty cycle, and clock domain as `Ref_Clock`, preventing Post-CTS clock tree latency from distorting I/O budgets.
- **`Derived_Clk_Signal`** (`SYS_SYNC` source-synchronous interfaces): Resolves the clock signal to its physical pad and emits `create_generated_clock` in Section 5 anchored to `Ref_Clock`'s real surviving `source_pin` (`SOC-L04` prevents self-referencing or virtual sources).
- **`Timing_Type = TEMPLATE`**: Renders a built-in template from `templates/io/` (`rgmii_ddr`, `spi_master`, `i2c_od`) or a custom `.sdc` file with `Template_Params` (e.g., `tco_max=2.5;tco_min=0.5;clk_sig=SPI0_SCLK`).

---

#### Sheet 6: `6_CDC` (Required)

- Columns: `Rule_ID | Type (GLOBAL|BRIDGE|INST|INCLUDE) | Mode_Scope | View_Scope | Src_Clk | Dst_Clk | Ref_or_Template_or_File | Target_Pattern | Stages | Margin | Bus_Factor | Owner | Reason`
- `GLOBAL`: Matches synchronizer standard cells across the design by `ref_name` wildcard (e.g., `*SYNC2FF*`).
- `BRIDGE`: Expands a built-in CDC template (`std_async_fifo`, `std_dmux_handshake`, `arm_adb400`, `axi_async_bridge`) or custom `.tcl` path at `Target_Pattern`.
- `INST`: Emits deterministic constraints for custom instances (`Ref_or_Template_or_File` = `GRAY_PTR`, `DMUX_DATA`, or `QUASI_STATIC`).
- `INCLUDE`: Loads an external Git-managed `cdc_rules.yaml` file (see Section 5.5).
- Bus delay formula: `T_BUS = (Bus_Factor if set else Margin * (Stages - 1)) * T_DST`, where `Margin` defaults to `1_Overview.cdc_sync_margin` (`0.8`) and `Stages` defaults to `2`.

---

#### Sheet 7: `7_Exceptions` (Required)

- Columns: `Ex_ID | Type (FP|MCP|CASE|RAW_SDC|FILE) | Mode_Scope | Stage_Scope (ALL|PRE_CTS|POST_CTS) | View_Scope | From | Through | To | Value_or_SDC | Owner | Reason`
- `Value_or_SDC` by `Type`:
  - `FP`: empty (setup & hold), `-hold`, or `-setup` (`SOC-L05` flags any full `set_false_path` that clobbers a Layer 2 CDC or `CLKEN` MCP).
  - `MCP`: `<setup_n>` (implies `hold = setup_n - 1`) or `<setup_n>:<hold_n>` (e.g., `2:1`, `3:0`).
  - `CASE`: `0` or `1` (target goes in `To`).
  - `RAW_SDC`: single raw SDC line (supports `${_hier}`).
  - `FILE`: path to a Git-managed `exceptions/*.sdc` file.

**Smart Object Inference (`From` / `Through` / `To`)**:
- Empty -> omitted.
- Starts with `[` -> raw Tcl collection expression (only `${_hier}` substituted).
- Explicit prefixes (recommended):
  - `clk:<name>` -> `[get_clocks <name>]`
  - `port:<name>` -> `[get_ports <name>]`
  - `cell:<rel_pat>` -> `[get_cells -quiet "${_hier}<rel_pat>"]`
  - `pin:<rel_pat>` -> `[get_pins -quiet "${_hier}<rel_pat>"]`
  - `top_cell:<abs_pat>` / `top_pin:<abs_pat>` -> no `${_hier}` prepended.
- Unprefixed token:
  1. Matches a surviving clock name -> `[get_clocks <tok>]`.
  2. Contains `/` -> treated as relative cell (if last segment contains `_reg` or ends with `*`) or pin.
  3. Bare unknown identifier (no prefix, no `/`, not a clock) -> **`SOC-L10 ERROR`** (prevents silent broken constraints).

---

#### Sheet 8: `8_Clock_Groups` (Optional)

Leave empty in normal flows; `ClockRelations` computes all groups automatically from `soc_crg` domains, `3_Macro_Clocks`, and derived/virtual I/O clocks. Use only for special overrides:

- Columns: `Rule_ID | Relation (SYNC_MERGE|ASYNC|PHYS_EXCL|LOG_EXCL) | Mode_Scope | Group_A | Group_B | Notes`
- `Group_A` / `Group_B`: domain reference (`dom:<domain_name>`) or comma-separated clock names.
- `SYNC_MERGE`: merges `Group_B`'s domain into `Group_A` (treats them as synchronous).

---

### 5.5 Authoring Git-Managed Text Rules & Custom Templates

#### External CDC Rules (`cdc_rules.yaml`)

Referenced from `6_CDC` via `Type = INCLUDE`:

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

#### External Exceptions (`exceptions/*.sdc`)

Referenced from `7_Exceptions` via `Type = FILE`. Annotate each logical exception with metadata comments and use `${_hier}` for hierarchy-relative paths:

```tcl
# @id EX_NPU_CFG_01
# @mode ALL
# @stage ALL
# @view INTERNAL
# @owner zhangsan
# @reason Static CSR configuration written only when NPU engine is halted
set_false_path -from [get_cells -quiet "${_hier}u_cfg_reg/static_mode_q_reg*"]
```

#### Built-In & Custom Templates

Built-in templates ship inside `tools/soc_sdc/templates/`:
- **CDC (`templates/cdc/`)**: `std_async_fifo.tcl`, `std_dmux_handshake.tcl`, `arm_adb400.tcl`, `axi_async_bridge.tcl`, `example_custom_cdc.tcl`.
- **I/O (`templates/io/`)**: `rgmii_ddr.sdc`, `spi_master.sdc`, `i2c_od.sdc`, `example_custom_io.sdc`.

Custom templates can be referenced by relative path in `6_CDC` (`BRIDGE`) or `5_IO_Timing` (`TEMPLATE`). `soc_sdc` substitutes all placeholders with static literals (zero Tcl variables remain):

| Placeholder | Available In | Value |
| :--- | :--- | :--- |
| `${INST_HIER}` | CDC | Resolved full instance hierarchy path |
| `${SRC_CLK}`, `${DST_CLK}` | CDC | Launch and capture clock names |
| `${T_SRC}`, `${T_DST}`, `${T_MIN}`, `${T_BUS}` | CDC (and `${T_SRC}`/`${T_DST}` in I/O) | Exact 4-decimal ns budgets (`min(T_SRC, T_DST)`, bus budget) |
| `${REF_CLK}`, `${VCLK}`, `${PADS}`, `${DERIVED_CLK_PAD}` | I/O | Reference clock, virtual clock, resolved pad list, derived clock pad |
| `${OPT_MAX_DELAY}` | Both | `-ignore_clock_latency` (Synopsys/Cadence) or `-datapath_only` (Vivado) |
| `${FILTER_SYNC_IN}`, `${FILTER_SEQ}`, `${FULL_NAME_ATTR}`, `${SIZEOF}` | Both | Dialect-native pin/cell filters, hierarchical `full_name`/`NAME` attribute, and `sizeof_collection` / `llength` |
| `${<PARAM_KEY_UPPER>}` | I/O | Any `k=v` entry passed via `Template_Params` (e.g., `tco_max=2.5` -> `${TCO_MAX}`) |

---

### 5.6 Cut Profiles (`cuts.yaml`) & Ad-Hoc CLI Overrides

Every build automatically generates the two baseline cuts:
- **`all_rtl`**: entire hierarchy flattened (`rtl` everywhere).
- **`all_etm`**: all top-level subsystems treated as black-box `etm`.

Define arbitrary mixed-depth signoff cuts in `cuts.yaml` (pointed to by `1_Overview.cuts_file`):

```yaml
cuts:
  all_rtl:
    default: rtl
  all_etm:
    default: etm
  tapeout_mix:
    default: rtl
    u_npu_sub: etm                        # NPU black-box (prunes u_npu_sub/u_npu_crg & cross HW_REQ)
    u_cpu_sub: rtl                        # CPU shell flat (keeps u_cpu_sub/u_cluster0/u_cpu_crg)
    u_cpu_sub/u_cluster0/u_core0: etm     # Core0 black-box (prunes core0 internal rules & CLKEN)
    u_cpu_sub/u_cluster0/u_core1: etm
```

**View Resolution Precedence** (per subsystem node during DFS):
1. Exact `abs_hier` match in `cut_profile.overrides`
2. `Inst_ID` match in `cut_profile.overrides`
3. `Default_Cut` column in `2_Instances` (unless the cut forces its default, such as `all_rtl`/`all_etm`)
4. `cut_profile.default`

**Ad-Hoc CLI Cut** (no file edits needed):

```bash
soc_sdc build soc_top_sdc.xlsx -o out/soc_top \
  --cut-name adhoc_v1 \
  --cut u_isp_sub=ilm \
  --cut u_cpu_sub/u_cluster0/u_core0=etm
```

---

### 5.7 Consuming Outputs in PrimeTime, Tempus, and Vivado

Every flow is driven by `<out_dir>/manifest.yaml`, which lists exact load orders per `(cut, dialect, mode)`.

#### Functional Mode (Synopsys PrimeTime / Fusion Compiler)

```tcl
# 1. Load static functional mode SDC (all 9 sections)
read_sdc out/soc_top_sdc/synopsys/cuts/tapeout_mix/modes/func_turbo.sdc

# 2. Load static clock symbol table (defines SOC_ALL_CLKS, SOC_REAL_CLKS, SOC_VCLKS, SOC_DOM_*)
source out/soc_top_sdc/synopsys/cuts/tapeout_mix/clock_lists/turbo_clocks.tcl

# 3. Load stage skeleton (Pre-CTS or Post-CTS — safely excludes SOC_VCLKS)
source out/soc_top_sdc/physical/stage_post_cts.tcl

# 4. Load backend PD/STA corner script (based on physical/corner_template.tcl)
source pd_scripts/corner_ssg_0p72v_125c.tcl
```

#### Functional Mode (Cadence Tempus / Innovus MMMC)

Point each constraint mode in your MMMC view definition file to:
1. `out/soc_top_sdc/cadence/cuts/<cut>/modes/func_<mode>.sdc`
2. `out/soc_top_sdc/cadence/cuts/<cut>/clock_lists/<mode>_clocks.tcl`
3. `out/soc_top_sdc/physical/stage_<pre|post>_cts.tcl` *(auto-enables & restores `set_interactive_constraint_modes` when sourced interactively in Innovus MMMC mode)*
4. Backend corner constraints (`derate`, `pocv`, `uncertainty`, `max_transition`).

#### Functional Mode (AMD Vivado)

Because Section 7/9 static files include empty-collection `if {[llength ...] > 0}` guards, load Vivado files in unmanaged mode (also noted in the file header):

```tcl
read_xdc -unmanaged out/soc_top_sdc/vivado/cuts/all_rtl/modes/func_turbo.sdc
```

#### DFT Modes (5 First-Class Modes)

For every `(cut, dialect)`, `soc_sdc` emits five zero-clock case bases:
`stuckat_shift`, `stuckat_capture`, `atspeed_shift`, `atspeed_capture`, `mbist`.

Load in the exact order recorded under `cuts.<cut>.dialects.<dialect>.dft_modes.<m>.load_order` in `manifest.yaml`:

```tcl
# 1. Zero-clock Pinmux + pruned CRG case base (guaranteed 0 create_clock / set_clock_groups)
read_sdc out/soc_top_sdc/synopsys/cuts/tapeout_mix/dft/case_stuckat_shift.sdc

# 2. DFT team's clock/ATPG SDC (EXT_DFT_SDC) OR optional dft/basic_clks_stuckat_shift.sdc
read_sdc ext_dft/tessent_stuckat_shift.sdc

# 3. Backend physical stage + corner constraints
```

> If `dft_emit_basic_clks = TRUE` **and** an `EXT_DFT_SDC` is configured for the same mode, `manifest.yaml` prioritizes the external DFT `.sdc` in `load_order` and notes the override in `audit/signoff_audit_report.md`.

---

### 5.8 Running Real-Netlist Signoff Self-Check

Static SDCs can silently degrade if an RTL rename breaks a `-quiet` pin/cell pattern. For every `(cut, mode)`, `soc_sdc` generates a self-contained PrimeTime/Tempus verification script:

```tcl
# In PrimeTime or Tempus, after reading gate-level netlist + func_<mode>.sdc:
source out/soc_top_sdc/audit/pt_tempus_self_check_tapeout_mix_turbo.tcl
```

The script automatically detects PrimeTime vs. Tempus and runs three hard checks:
1. **Empty-Collection Audit**: Queries every `EXT_HW_REQ`, `CLKEN`, `GLOBAL`/`BRIDGE`/`INST` CDC, and `7_Exceptions` target object in the real netlist. Any zero-hit query emits `ERROR [SOC-AUDIT-EMPTY] <Rule_ID>: <expr>` and fails the audit.
2. **Exception Shadowing Audit**: Runs `report_exceptions -ignored` (PrimeTime), `report_path_exceptions` (Tempus Stylus), or `report_exceptions -redundant` (Tempus Legacy) to catch overwritten Layer 2 CDC or MCP rules.
3. **Timing Completeness Summary**: Runs `check_timing -verbose` summarizing `no_clock`, `unconstrained_endpoints`, `multiple_clock`, and `loops`, returning a clear `PASS` / `FAIL` status.

---

## 6. Output Directory Layout & `manifest.yaml` v2.0

```text
out/<chip>_sdc/
├── manifest.yaml                                  # MMMC/DMSA master index (schema v2.0)
├── <chip>_handoff.yaml                            # Generated only when scope = SUBSYS
├── synopsys/                                      # cadence/ and vivado/ are fully symmetric
│   └── cuts/
│       ├── all_rtl/
│       │   ├── modes/
│       │   │   ├── func_lp.sdc
│       │   │   ├── func_mid.sdc
│       │   │   ├── func_nom.sdc
│       │   │   └── func_turbo.sdc
│       │   ├── dft/
│       │   │   ├── case_stuckat_shift.sdc
│       │   │   ├── case_stuckat_capture.sdc
│       │   │   ├── case_atspeed_shift.sdc
│       │   │   ├── case_atspeed_capture.sdc
│       │   │   ├── case_mbist.sdc
│       │   │   └── basic_clks_<m>.sdc             # Only if dft_emit_basic_clks = TRUE
│       │   └── clock_lists/
│       │       ├── lp_clocks.tcl
│       │       └── ...
│       ├── all_etm/
│       └── <custom_cut>/                          # From cuts.yaml or --cut-name
├── cadence/                                       # Identical tree for Cadence Tempus/Innovus
├── vivado/                                        # Identical tree for AMD Vivado XDC
├── physical/
│   ├── stage_pre_cts.tcl                          # Pre-CTS latency/slew on SOC_REAL_CLKS only
│   ├── stage_post_cts.tcl                         # set_propagated_clock on SOC_REAL_CLKS only
│   └── corner_template.tcl                        # Annotated derate/POCV/ICG/uncertainty template
└── audit/
    ├── signoff_audit_report.md                    # Cut pruning, clocks, domains, Pinmux, CDC/Ex ledger
    └── pt_tempus_self_check_<cut>_<mode>.tcl      # Real-netlist empty-collection & exception check
```

---

## 7. Static Linter Rules (`SOC-L01` – `SOC-L15`)

| Code | Default | `--strict` | Description |
| :--- | :--- | :--- | :--- |
| **`SOC-L01`** | `ERROR` | `ERROR` | Duplicate clock name within the same mode (across CRG, `3_Macro_Clocks`, derived I/O, or virtual clocks). |
| **`SOC-L02`** | `ERROR` | `ERROR` | `MODE_MATRIX` references a `CRG_Mode` or `Pinmux_Scenario` missing from upstream manifests. |
| **`SOC-L03`** | `ERROR` | `ERROR` | `5_IO_Timing` logical signal is unmapped in the active `Pinmux_Scenario` or blocked by `in_muxes`. |
| **`SOC-L04`** | `ERROR` | `ERROR` | `SYS_SYNC` derived I/O clock lacks a surviving real `source_pin`, references a `VIRTUAL` clock, or self-references. |
| **`SOC-L05`** | `ERROR` | `ERROR` | Exception shadowing: a full `set_false_path` (without `-hold`) overrides a Layer 2 CDC `set_max_delay` or `CLKEN` MCP. |
| **`SOC-L06`** | `ERROR`/`WARN` | `ERROR` | Missing `CLKEN`/`EXT_HW_REQ` signal in CRG manifest (`ERROR`); duplicate same-CRG `resolved_in_crg: true` `EXT_HW_REQ` (`WARN`); surviving unabsorbed or dynamically downgraded `HW_REQ` missing a `4_Links` entry (`WARN`, `ERROR` under `--strict`). |
| **`SOC-L07`** | `WARN` | `ERROR` | Missing `Owner` or `Reason` on `4_Links`, `6_CDC`, or `7_Exceptions`. |
| **`SOC-L08`** | `ERROR` | `ERROR` | Subsystem hierarchy cycle, missing `Parent_Inst`, or `Hier_Path` not nested under parent's hierarchy. |
| **`SOC-L09`** | `WARN` | `WARN` | Synchronous path crossing different voltage domains (supports both scalar `voltage_mv` and stitched `sub_modes.<cid>.voltage_mv`). |
| **`SOC-L10`** | `ERROR` | `ERROR` | Unprefixed bare token in `7_Exceptions` `From`/`Through`/`To` is neither a known clock nor a hierarchical path. |
| **`SOC-L11`** | `INFO` | `INFO` | Same-root split-domain internal CDC explicitly recognized and allowed without false same-domain warnings. |
| **`SOC-L12`** | `ERROR` | `ERROR` | Attempt to feed an `EXPAND` multi-clock output from one independent CRG into another inside `soc_sdc`. |
| **`SOC-L13`** | `ERROR` | `ERROR` | **ETM Reverse Clock-Out**: a pruned CRG drives a surviving CRG via a non-shared clock (`is_shared_root == false`) without a replacement clock in `3_Macro_Clocks`. |
| **`SOC-L14`** | `ERROR` | `ERROR` | Mounted `RAW_IP` (`DIRECT`) or external `exceptions/*.sdc` contains `current_instance` or unresolved `# FIXME_REVIEW`. |
| **`SOC-L15`** | `ERROR` | `ERROR` | Emitted static `.sdc` contains forbidden runtime leftovers (`proc `, `::SOC_`, `::CRG_`, `$_view`, `current_instance`) or unstripped `# @crg_*` anchors when `strip_internal_anchors = TRUE`. |

---

## 8. Testing & Verification

The repository includes 14 automated test suites (43 tests) covering live upstream integration, YAML IR & lossless `yaml <-> xlsx` conversion, semantic review diffs, 4-anchor cut pruning, shared-root re-emission, cross-CRG `HW_REQ` dynamic downgrade, vector bit expansion, 3-dialect syntax compliance, DFT dual-track constraints, all `SOC-L01`–`SOC-L15` rules, `tclsh` sandbox execution, and property/stress testing:

```bash
# Run the full test suite
pytest -v

# Run only the live multi-tool realistic SoC integration tests
pytest tests/test_12_real_soc_integration.py -v

# Run strict stress & property tests (deep hierarchy, 40-mode/200-clock scale, fuzzing)
pytest tests/test_13_strict_stress_and_property_tests.py -v
```

### Repository Layout

```text
sdc_gen/
├── LICENSE
├── README.md
├── pyproject.toml
├── tools/soc_sdc/                    # Compiler package (cli, model, excel_io, yaml_io,
│   │                                 # diff_tool, text_rules, upstream, cut_engine,
│   │                                 # domain_solver, dialects, compiler, raw_importer,
│   │                                 # linter, audit, verifier)
│   └── templates/                    # Built-in CDC (.tcl) and I/O (.sdc) templates
├── examples/
│   ├── build_examples.py             # Minimal self-contained demo generator
│   └── real_soc_sim/                 # Realistic multi-CRG + Pinmux + nested SUBSYS SoC sim
└── tests/                            # 14 pytest verification suites (test_01 .. test_14)
```
