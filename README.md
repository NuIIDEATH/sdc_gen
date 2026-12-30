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

`soc_sdc` compiles structured **8-sheet Excel** or **LLM-friendly `spec.yaml`** timing specs—together with upstream `soc_crg` (v1.2+), `pinmux_gen` (v1.3+), and nested subsystem handoffs—into flat, deterministic `.sdc` packages for **Synopsys**, **Cadence**, and **Vivado** in one build.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/before-after.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/before-after.svg">
    <img src="./assets/readme/en/before-after.svg" width="100%" alt="Before and after: legacy runtime Tcl SDC constraints compared against soc_sdc v2.0 deterministic compile-time static compilation.">
  </picture>
</p>

## Quick Start

Requires Python 3.10+ (`tclsh` optional for local sandbox checks).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

Start a new project or build the bundled SoC example:

```bash
# 1. Create a starter spec (choose styled Excel or LLM-friendly YAML)
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. Lint and compile all 3 dialects (synopsys/, cadence/, vivado/) + physical/ + audit/
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict
```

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

- **Three dialects from one build**: Emits symmetric `synopsys/`, `cadence/`, and `vivado/` constraint trees with native pin/cell filter attributes, `-datapath_only` vs `-ignore_clock_latency`, and virtual-clock-safe physical stage scripts.
- **Any-depth ETM / ILM / RTL cuts**: Mix flat RTL, ILM, and black-box ETM partitions in `cuts.yaml` or via `--cut u_npu_sub=etm`. Dead CRG instances and clocks are pruned cleanly, surviving shared roots are re-emitted without regex patching, and ETM reverse clock-outs are caught statically (`SOC-L13`).
- **First-class DFT & backend handoff**: Generates 5 zero-clock DFT case bases (`stuckat_*`, `atspeed_*`, `mbist`), static `clock_lists/`, Innovus-MMMC-safe `physical/stage_{pre,post}_cts.tcl`, and gate-level `audit/pt_tempus_self_check_*.tcl`.
- **Legacy IP onboarding**: `soc_sdc import-raw-sdc` prefixes vendor `.sdc` files offline (handling nested `[list ...]` and bus indices) and flags cross-scope commands for review.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/section-review.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/section-review.svg">
    <img src="./assets/readme/en/section-review.svg" width="100%" alt="02 Built for LLM authoring and human signoff.">
  </picture>
</p>

Edit constraints in styled 8-sheet Excel or author directly in canonical `spec.yaml`, convert losslessly in either direction, and review changes with key-aligned risk tagging:

```bash
# Lossless bidirectional conversion between Excel and YAML
soc_sdc xlsx2yaml work/soc_top_sdc.xlsx -o work/soc_top_sdc.yaml
soc_sdc yaml2xlsx work/soc_top_sdc.yaml -o work/soc_top_sdc.xlsx

# Semantic signoff diff (compare .xlsx/.yaml specs OR two compiled build directories)
soc_sdc diff baseline/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/en/dark/diff-proof.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/en/diff-proof.svg">
    <img src="./assets/readme/en/diff-proof.svg" width="100%" alt="Real soc_sdc diff output showing HIGH impact tags on clock period and new false path changes with SOC-L05 and SOC-L07 review reminders.">
  </picture>
</p>

## Documentation

| Guide | English | 简体中文 |
| :--- | :--- | :--- |
| **User Manual** — CLI, 8-sheet Excel, `spec.yaml`, cuts, EDA integration, `SOC-L01`–`SOC-L15` | [docs/user_guide_en.md](./docs/user_guide_en.md) | [docs/user_guide_zh.md](./docs/user_guide_zh.md) |
| **Developer Guide** — Architecture, IR, 4-anchor state machine, solver, extensions, tests | [docs/dev_guide_en.md](./docs/dev_guide_en.md) | [docs/dev_guide_zh.md](./docs/dev_guide_zh.md) |

## License

[MIT License](./LICENSE) © 2026 NullDEATH☆
