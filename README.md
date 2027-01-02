<p align="right">
  <strong>English</strong> · <a href="./README_zh.md">简体中文</a> ·
  <a href="./docs/user_guide_en.md">User Guide</a> · <a href="./docs/dev_guide_en.md">Developer Guide</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/hero.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/hero.svg">
    <img src="./assets/readme/en/hero.svg" width="100%" alt="soc_sdc v2.0: compile one SoC timing spec into zero-runtime-Tcl SDC constraints for Synopsys, Cadence, and Vivado.">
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

`soc_sdc` compiles 8-sheet Excel or canonical `spec.yaml` timing specs—together with `soc_crg` / `pinmux_gen` manifests, Git text rules, and nested subsystem handoffs—into flat, zero-runtime-Tcl static SDC packages for Synopsys, Cadence, and Vivado to feed SoC and subsystem STA/implementation flows.

<p align="center"><a href="#quick-start">Quick Start</a> · <a href="#soc-development-tools">SoC Development Tools</a> · <a href="#documentation">Documentation</a></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/before-after.svg">
    <img src="./assets/readme/en/before-after.svg" width="100%" alt="Before and after: legacy runtime Tcl SDC constraints compared against soc_sdc v2.0 deterministic compile-time static compilation.">
  </picture>
</p>

## Quick Start

Requires Python 3.10+ (`tclsh` is optional for local syntax/sandbox checks).

```bash
# 1. Install
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# 2. Run static checks and compile the bundled SoC demo (all 3 dialects)
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict
```

Expected output:

```text
WARN SOC-L09 [LP:hw_req_npu_to_top]: Mode 'LP': cross-voltage path 'hw_req_npu_to_top' (npu:680.0mV -> top:750.0mV)
WARN SOC-L09 [MID:hw_req_npu_to_top]: Mode 'MID': cross-voltage path 'hw_req_npu_to_top' (npu:750.0mV -> top:800.0mV)
Lint summary: 0 ERROR, 2 WARN, 0 INFO
WARN SOC-L09 [LP:hw_req_npu_to_top]: Mode 'LP': cross-voltage path 'hw_req_npu_to_top' (npu:680.0mV -> top:750.0mV)
WARN SOC-L09 [MID:hw_req_npu_to_top]: Mode 'MID': cross-voltage path 'hw_req_npu_to_top' (npu:750.0mV -> top:800.0mV)
Built manifest: out/demo_soc/manifest.yaml
Audit report:   out/demo_soc/audit/signoff_audit_report.md
```

Generated deliverables under `out/demo_soc/`:

- `synopsys/`, `cadence/`, `vivado/` — per-cut (`all_rtl`, `all_etm`, `tapeout_mix`) static functional `modes/func_<mode>.sdc`, 5 zero-clock `dft/case_<m>.sdc` bases, and `clock_lists/<mode>_clocks.tcl`
- `physical/` — `stage_pre_cts.tcl`, `stage_post_cts.tcl` (virtual clocks excluded), and `corner_template.tcl`
- `audit/` — `signoff_audit_report.md` and gate-level `pt_tempus_self_check_<cut>_<mode>.tcl` scripts
- `manifest.yaml` — provenance hashes, partition views, pruned clocks, and MMMC load order

### Common Workflows & CLI Reference

```bash
# Start a new spec (interactive 8-sheet Excel with auto-masking or LLM-friendly YAML)
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# Override partition cuts on the fly (rtl / ilm / etm)
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc \
  --cut-name adhoc_etm --cut u_npu_sub=etm --cut u_peri_sub=ilm

# Lossless Excel <-> YAML conversion and semantic review diff
soc_sdc xlsx2yaml examples/v2_demo/soc_top_sdc.xlsx -o work/soc_top_edited.yaml
soc_sdc diff examples/v2_demo/soc_top_sdc.xlsx work/soc_top_edited.yaml --format md -o review_diff.md
```

| Command | Purpose |
| :--- | :--- |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <out>` | Generate starter Excel or YAML spec + `cuts.yaml`, `cdc_rules.yaml`, `exceptions/` scaffolds |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut ...]` | Compile 3-dialect static SDCs, 5 DFT modes, `clock_lists/`, `physical/`, `audit/`, `manifest.yaml` |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut ...]` | Run `SOC-L01`–`SOC-L15` static gate checks without writing build outputs |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | Convert `spec.yaml` to styled 8-sheet Excel with dropdowns and conditional auto-masking |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | Export 8-sheet Excel losslessly back to canonical `spec.yaml` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <report>] [--exit-code]` | Semantic review diff across `.xlsx`/`.yaml` specs or compiled build directories |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <path> -o <out.sdc>` | Offline hierarchy prefixer & `# FIXME_REVIEW` scanner for legacy vendor IP `.sdc` |

## How It Works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture_pipeline.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture_pipeline_light.png">
    <img src="./docs/assets/architecture_pipeline_light.png" width="100%" alt="soc_sdc v2.0 compilation pipeline architecture from Excel/YAML inputs and upstream CRG/Pinmux manifests to 3-dialect static outputs.">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/section-workflow.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/section-workflow.svg">
    <img src="./assets/readme/en/section-workflow.svg" width="100%" alt="01 One spec, three dialects, zero runtime Tcl.">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/workflow-board.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/workflow-board.svg">
    <img src="./assets/readme/en/workflow-board.svg" width="100%" alt="soc_sdc three-stage pipeline: Author and Inputs, Static Cut Engine and 3-Bucket Solver, and Signoff Outputs for Synopsys, Cadence, and Vivado.">
  </picture>
</p>

### Upstream `MANIFEST` Contracts, Scenarios & Hierarchy Mapping

`soc_sdc` consumes upstream generators strictly through static manifest files (`Integration_Mode = MANIFEST` in `2_Instances`), with zero runtime coupling:

- **`CRG` (`soc_crg` v1.2+ manifest)**: Maps `1_Overview` `MODE_MATRIX.CRG_Mode` to `artifacts.sdc.dialects.<synopsys|cadence|vivado>.modes.<mode>.core` and `dft_modes.<m>` (ignoring `standalone`). Before compilation, it enforces clock-set conservation (`(⋃ inst_clocks) ∪ external_boundary_clocks ∪ shared_root_clocks == ⋃ domains`), strips `# @crg_preamble_begin/end` and `# @crg_epilogue`, substitutes `${_crg_hp}` / `${_crg_blk_hp}` from `2_Instances.Hier_Path`, and prunes dead CRG instances under ETM cuts via 4 anchors (`@crg_inst`, `@crg_ext_root`, `@crg_shared_root`, `@crg_hw_req_cross`).
- **`PINMUX` (`pinmux_gen` v1.3+ manifest)**: Maps `MODE_MATRIX.Pinmux_Scenario` (`FUNC_BASE` or named scenario) and `dft_pinmux_mode_map` to `artifacts.sdc.{func_base,exceptions,scenarios,dft_modes}`. It strips `# @pinmux_preamble_begin/end` and `# @pinmux_epilogue`, substitutes `${_pmx_hp}` (from `2_Instances.Hier_Path`) and `${_pmx_padring}` (from `padring.inst_name`), and resolves logical `5_IO_Timing` signals to physical pads via `scenario_selections.<sc>.{pads,in_muxes}`.
- **Nested `SUBSYS` handoffs**: A `SUBSYS` build emits a self-only `<subsys>_handoff.yaml` carrying relative-path `CLKEN`, `EXT_HW_REQ`, `CDC`, and `Exceptions` rules. At `CHIP_TOP`, each subsystem's `Hier_Path` (and optional `Parent_Inst`) is prefixed automatically and filtered by the active cut view (`rtl`, `ilm`, or `etm`).

### Static SDC Compilation vs. STA Signoff (Scope & Limitations)

`soc_sdc` is a **compile-time static SDC compiler**, not a timing engine:

- **What `soc_sdc` does**: Generates deterministic, zero-runtime-Tcl `.sdc` constraint sets (9-section ordering with Layer 1 async bounds before Layer 2 CDC/CLKEN), zero-clock DFT case bases, static `clock_lists/`, virtual-clock-safe `physical/` skeletons, semantic spec/build diffs, and `SOC-L01`–`SOC-L15` static consistency checks.
- **What STA signoff still owns**: Reading the synthesized/routed netlist, Liberty/SPEF parasitics, corner-specific derates/POCV/uncertainty (`physical/corner_template.tcl`), test clock creation (Tessent/TestMAX/Modus or `EXT_DFT_SDC`), and running the emitted `audit/pt_tempus_self_check_*.tcl` scripts in PrimeTime/Tempus to catch empty netlist collections.
- **Known boundaries**:
  - Multi-CRG clock stitching is owned by `soc_crg`; `soc_sdc` rejects feeding a CRG `EXPAND` multi-clock output into another independent CRG (`SOC-L12`).
  - Legacy `RAW_IP` (`DIRECT`) files must be converted offline with `soc_sdc import-raw-sdc` and manually cleared of `# FIXME_REVIEW` markers; `current_instance` is blocked (`SOC-L14`).
  - Optional local `tclsh` sandbox checks validate Tcl syntax and command shapes only—they do not substitute for gate-level netlist checks in commercial EDA tools.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/section-review.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/section-review.svg">
    <img src="./assets/readme/en/section-review.svg" width="100%" alt="02 Built for LLM authoring and human signoff.">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/diff-proof.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/diff-proof.svg">
    <img src="./assets/readme/en/diff-proof.svg" width="100%" alt="soc_sdc diff semantic signoff output card showing HIGH/MEDIUM/LOW risk tags and review checklist.">
  </picture>
</p>

### Live Real Captures (From `examples/v2_demo`)

#### 1. Live 8-Sheet Excel Workbook (`soc_top_sdc.xlsx`)

<p align="center">
  <img src="./docs/assets/real_excel_workbook_capture.png" width="100%" alt="Live workbook capture read directly from examples/v2_demo/soc_top_sdc.xlsx showing styled headers, dropdown validations, and all 8 sheet tabs.">
</p>

#### 2. Verbatim 3-Dialect Static SDC Output (`synopsys/` · `cadence/` · `vivado/`)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_3dialect_sdc_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_3dialect_sdc_capture_light.png">
    <img src="./docs/assets/real_3dialect_sdc_capture_light.png" width="100%" alt="Side-by-side verbatim output from compiled Synopsys, Cadence, and Vivado func_nom.sdc highlighting native pin filters, -ignore_clock_latency vs -datapath_only, and sizeof_collection vs llength.">
  </picture>
</p>

#### 3. Live CLI Build, Artifact Tree & Verbatim `signoff_audit_report.md`

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_audit_and_tree_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_audit_and_tree_capture_light.png">
    <img src="./docs/assets/real_audit_and_tree_capture_light.png" width="100%" alt="Live terminal execution of soc_sdc build --strict, generated 3-dialect output directory tree, and verbatim audit/signoff_audit_report.md tables.">
  </picture>
</p>

### Visual Walkthrough & Previews

#### Dual-Track Authoring: Styled 8-Sheet Excel ⇄ LLM-Native `spec.yaml`

<p align="center">
  <img src="./docs/assets/excel_8sheet_preview.png" width="100%" alt="Side-by-side preview of the styled 8-sheet Excel workbook with dropdown validations and lossless canonical spec.yaml.">
</p>

#### Static Build, Lossless Conversion & Review Diff (`soc_sdc diff`)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cli_build_and_diff.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cli_build_and_diff_light.png">
    <img src="./docs/assets/cli_build_and_diff_light.png" width="100%" alt="Terminal screenshot showing soc_sdc build --strict, xlsx2yaml conversion, and soc_sdc diff output with HIGH impact tags and SOC-L05/L07 reminders.">
  </picture>
</p>

#### Any-Depth Cut Profile & 4-Anchor CRG Pruning (`tapeout_mix`)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cut_pruning_flow.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cut_pruning_flow_light.png">
    <img src="./docs/assets/cut_pruning_flow_light.png" width="100%" alt="Any-depth Cut Profile pruning diagram illustrating RTL, ILM, and ETM partitions, 4-anchor CRG state machine, and 9-section static SDC ordering.">
  </picture>
</p>

## SoC Development Tools

`soc_sdc` reads timing manifests from `soc_crg` and `pinmux_gen`. Set `2_Instances.Hier_Path` to match the RTL hierarchy assembled in `MICA`, then build static SDC packages for Synopsys, Cadence, and Vivado. Use `csr_gen` for register RTL and `soc_upf` for power intent as needed.

| Tool | Use it for | How it fits here |
| :--- | :--- | :--- |
| [`csr_gen`](https://github.com/NuIIDEATH/soc_csr_gen) | Register RTL and software headers | Generates static config CSRs you can target in `7_Exceptions` (`FP`/`CASE`) or `6_CDC` (`QUASI_STATIC`). |
| [`soc_crg`](https://github.com/NuIIDEATH/soc_crg) | Clock and reset generation | Direct manifest input supplying clocks, mode periods, domains, `clken`/`hw_req` metadata, and anchored core/DFT SDCs. |
| [`pinmux_gen`](https://github.com/NuIIDEATH/pinmux) | Pad multiplexing and I/O controls | Direct manifest input for `CHIP_TOP` providing scenario/DFT case SDCs and logical-signal-to-pad mappings. |
| [`MICA`](https://github.com/NuIIDEATH/MICA) | RTL integration and wrappers | Defines the RTL instance hierarchy mirrored in `2_Instances.Hier_Path` and `cuts.yaml`. |
| **`soc_sdc`** (this project) | Timing constraints (SDC) | Compiles CRG/Pinmux manifests, subsystem handoffs, and timing specs into flat multi-dialect static SDCs. |
| [`soc_upf`](https://github.com/NuIIDEATH/upf_gen) | Power intent (UPF) | Provides parallel UPF power intent for multi-voltage STA/PnR alongside `SOC-L09` cross-voltage checks. |

## Documentation

| Guide | English | 简体中文 |
| :--- | :--- | :--- |
| **User Manual** — Full CLI, 8-sheet Excel, `spec.yaml`, cuts, PrimeTime/Tempus/Innovus/Vivado integration, `SOC-L01`–`SOC-L15` | [docs/user_guide_en.md](./docs/user_guide_en.md) | [docs/user_guide_zh.md](./docs/user_guide_zh.md) |
| **Developer Guide** — Architecture, IR dataclasses, 4-anchor state machine, 3-bucket solver, extensions, test structure | [docs/dev_guide_en.md](./docs/dev_guide_en.md) | [docs/dev_guide_zh.md](./docs/dev_guide_zh.md) |

### License

[MIT License](./LICENSE) © 2026 NullDEATH☆
