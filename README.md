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
  <img src="https://img.shields.io/badge/tests-47%20passed-16a34a?style=flat-square" alt="47 tests passed">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-475569?style=flat-square" alt="MIT License"></a>
</p>

`soc_sdc` is a pure-Python **compile-time static SDC compiler** for SoC and subsystem timing signoff. It consumes structured **8-sheet Excel** workbooks or **LLM-friendly `spec.yaml`**, Git-managed text rules (`cuts.yaml`, `cdc_rules.yaml`, `exceptions/*.sdc`), upstream `soc_crg` (v1.2+) and `pinmux_gen` (v1.3+) manifests, and nested subsystem handoffs to emit deterministic, flat, zero-runtime-Tcl constraints for **Synopsys**, **Cadence**, and **Vivado** in a single build.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/before-after.svg">
    <img src="./assets/readme/en/before-after.svg" width="100%" alt="Before and after: legacy runtime Tcl SDC constraints compared against soc_sdc v2.0 deterministic compile-time static compilation.">
  </picture>
</p>

## Architecture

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

## Quick Start & Usage

Requires Python 3.10+ (`tclsh` optional for local sandbox checks).

```bash
# Install
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# 1. Initialize a fresh spec (choose styled 8-sheet Excel or LLM-friendly YAML)
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. Run static signoff lint & compile all 3 dialects (synopsys/, cadence/, vivado/)
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict

# 3. Override partition cuts on the fly from CLI (rtl / ilm / etm)
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc \
  --cut-name adhoc_etm --cut u_npu_sub=etm --cut u_peri_sub=ilm
```

### CLI Commands at a Glance

| Command | Purpose |
| :--- | :--- |
| `soc_sdc init-template --scope chip_top\|subsys [--format xlsx\|yaml] -o <out>` | Generate starter Excel or YAML spec + `cuts.yaml`, `cdc_rules.yaml`, `exceptions/` scaffolds |
| `soc_sdc build <spec.xlsx\|spec.yaml> -o <out_dir> [--strict] [--cut ...]` | Compile 3-dialect static SDCs, 5 DFT modes, `clock_lists/`, `physical/`, `audit/`, `manifest.yaml` |
| `soc_sdc lint <spec.xlsx\|spec.yaml> [--strict] [--cut ...]` | Run `SOC-L01`–`SOC-L15` static gate checks without writing build outputs |
| `soc_sdc yaml2xlsx <spec.yaml> -o <spec.xlsx> [--inline]` | Convert LLM/Git `spec.yaml` to styled, dropdown-validated 8-sheet Excel |
| `soc_sdc xlsx2yaml <spec.xlsx> -o <spec.yaml> [--inline]` | Export 8-sheet Excel losslessly back to canonical `spec.yaml` |
| `soc_sdc diff <old> <new> [--format text\|md\|json] [-o <report>] [--exit-code]` | Semantic signoff review diff across `.xlsx`/`.yaml` specs or compiled build directories |
| `soc_sdc import-raw-sdc <vendor.sdc> --hier <path> -o <out.sdc>` | Offline hierarchy prefixer & `# FIXME_REVIEW` scanner for legacy vendor IP `.sdc` |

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

## Live Real Captures (From `examples/v2_demo`)

### 1. Live 8-Sheet Excel Workbook (`soc_top_sdc.xlsx`)

<p align="center">
  <img src="./docs/assets/real_excel_workbook_capture.png" width="100%" alt="Live workbook capture read directly from examples/v2_demo/soc_top_sdc.xlsx showing styled headers, dropdown validations, and all 8 sheet tabs.">
</p>

### 2. Verbatim 3-Dialect Static SDC Output (`synopsys/` · `cadence/` · `vivado/`)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_3dialect_sdc_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_3dialect_sdc_capture_light.png">
    <img src="./docs/assets/real_3dialect_sdc_capture_light.png" width="100%" alt="Side-by-side verbatim output from compiled Synopsys, Cadence, and Vivado func_nom.sdc highlighting native pin filters, -ignore_clock_latency vs -datapath_only, and sizeof_collection vs llength.">
  </picture>
</p>

### 3. Live CLI Build, Artifact Tree & Verbatim `signoff_audit_report.md`

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/real_audit_and_tree_capture.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/real_audit_and_tree_capture_light.png">
    <img src="./docs/assets/real_audit_and_tree_capture_light.png" width="100%" alt="Live terminal execution of soc_sdc build --strict, generated 3-dialect output directory tree, and verbatim audit/signoff_audit_report.md tables.">
  </picture>
</p>

## Visual Walkthrough & Previews

### 1. Dual-Track Authoring: Styled 8-Sheet Excel ⇄ LLM-Native `spec.yaml`

<p align="center">
  <img src="./docs/assets/excel_8sheet_preview.png" width="100%" alt="Side-by-side preview of the styled 8-sheet Excel workbook with dropdown validations and lossless canonical spec.yaml.">
</p>

### 2. Static Build, Lossless Conversion & Signoff Review Diff (`soc_sdc diff`)

```bash
soc_sdc xlsx2yaml examples/v2_demo/soc_top_sdc.xlsx -o work/soc_top_edited.yaml
soc_sdc diff examples/v2_demo/soc_top_sdc.xlsx work/soc_top_edited.yaml --format md -o review_diff.md
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cli_build_and_diff.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cli_build_and_diff_light.png">
    <img src="./docs/assets/cli_build_and_diff_light.png" width="100%" alt="Terminal screenshot showing soc_sdc build --strict, xlsx2yaml conversion, and soc_sdc diff output with HIGH impact tags and SOC-L05/L07 reminders.">
  </picture>
</p>

### 3. Any-Depth Cut Profile & 4-Anchor CRG Pruning (`tapeout_mix`)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/cut_pruning_flow.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/cut_pruning_flow_light.png">
    <img src="./docs/assets/cut_pruning_flow_light.png" width="100%" alt="Any-depth Cut Profile pruning diagram illustrating RTL, ILM, and ETM partitions, 4-anchor CRG state machine, and 9-section static SDC ordering.">
  </picture>
</p>

## Documentation

| Guide | English | 简体中文 |
| :--- | :--- | :--- |
| **User Manual** — Full CLI, 8-sheet Excel, `spec.yaml`, cuts, PrimeTime/Tempus/Innovus/Vivado integration, `SOC-L01`–`SOC-L15` | [docs/user_guide_en.md](./docs/user_guide_en.md) | [docs/user_guide_zh.md](./docs/user_guide_zh.md) |
| **Developer Guide** — Architecture, IR dataclasses, 4-anchor state machine, 3-bucket solver, extensions, 14-suite tests | [docs/dev_guide_en.md](./docs/dev_guide_en.md) | [docs/dev_guide_zh.md](./docs/dev_guide_zh.md) |

## License

[MIT License](./LICENSE) © 2026 NullDEATH☆
