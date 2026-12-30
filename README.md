# `soc_sdc` v2.0 — Compile-Time Static Multi-Dialect SoC SDC Compiler

<p align="center">
  <strong>English</strong> · <a href="README_zh.md">简体中文</a>
</p>

<p align="center">
  <a href="docs/user_guide_en.md">User Guide (EN)</a> ·
  <a href="docs/user_guide_zh.md">用户手册 (中文)</a> ·
  <a href="docs/dev_guide_en.md">Developer Guide (EN)</a> ·
  <a href="docs/dev_guide_zh.md">开发文档 (中文)</a>
</p>

`soc_sdc` is a pure-Python **compile-time static SDC compiler** for SoC and subsystem timing signoff. It consumes structured **8-sheet Excel workbooks** or **LLM-friendly `spec.yaml`**, Git-managed text rules (`cuts.yaml`, `cdc_rules.yaml`, `exceptions/*.sdc`), upstream `soc_crg` (v1.2+) and `pinmux_gen` (v1.3+) manifests, and self-only nested subsystem handoffs to emit deterministic, flat, zero-runtime-Tcl constraints for **Synopsys (PrimeTime / Fusion Compiler)**, **Cadence (Tempus / Genus / Innovus)**, and **AMD Vivado (XDC)** in a single build.

![soc_sdc v2.0 Architecture Pipeline](docs/assets/architecture_pipeline.png)

---

## Key Highlights

- **Zero Runtime Tcl**: Generated `.sdc` files contain zero `proc` definitions, zero `::SOC_*` / `::CRG_*` global arrays, zero `switch`/`foreach` mode routers, and zero `current_instance` calls.
- **One Build, Three Dialects**: A single `soc_sdc build` emits complete, symmetric `synopsys/`, `cadence/`, and `vivado/` constraint trees—including dialect-native pin/cell filters (`pin_direction`/`is_clock_pin` vs `direction`/`is_clock` vs `DIRECTION`/`!IS_CLOCK`, `full_name` vs `NAME`) and live-verified commercial EDA syntax.
- **Dual-Track Authoring (Excel ⇄ LLM `spec.yaml`)**: Edit in styled 8-sheet Excel workbooks with dropdown validations or author directly in `spec.yaml` (Schema v2.0) for LLM & Git PR workflows, with lossless `yaml2xlsx` / `xlsx2yaml` conversion.
- **Dedicated Signoff Review Diff (`soc_sdc diff`)**: Compare any pair of specs (`.xlsx` vs `.yaml`, `.xlsx` vs `.xlsx`, `.yaml` vs `.yaml`) or two compiled build directories with key-aligned matching, `HIGH`/`MEDIUM`/`LOW` impact classification, signoff checklists, and order-insensitive `clock_lists/` diffing.
- **Any-Depth Cut Profile Engine**: Mix `rtl`, `ilm`, and black-box `etm` partitions at arbitrary hierarchy depth via a 4-anchor CRG pruner (`@crg_inst`, `@crg_ext_root`, `@crg_shared_root`, `@crg_hw_req_cross`), two-bucket L2 CDC ordering, and `SOC-L13` ETM reverse clock-out protection.
- **Clean Front-End / Back-End Handoff**: Ships 5 zero-clock DFT mode bases (`stuckat_*`, `atspeed_*`, `mbist`), static `clock_lists/`, virtual-clock-safe `physical/stage_{pre,post}_cts.tcl` (with Innovus MMMC auto-guard), and gate-level `audit/pt_tempus_self_check_*.tcl` (PrimeTime + Tempus Stylus/Legacy).

---

## Visual Tour

### 1. Dual-Track Authoring: Styled 8-Sheet Excel ⇄ LLM-Native `spec.yaml`

![Excel 8-Sheet and YAML Preview](docs/assets/excel_8sheet_preview.png)

### 2. Static Build, Lossless Conversion & Semantic Signoff Review Diff

![CLI Build and Review Diff Screenshot](docs/assets/cli_build_and_diff.png)

### 3. Any-Depth Cut Engine & 4-Anchor CRG Pruning (`tapeout_mix`)

![Cut Profile Pruning Flow](docs/assets/cut_pruning_flow.png)

---

## Documentation Map

| Audience | English | 简体中文 | Contents |
| :--- | :--- | :--- | :--- |
| **Users / STA / Front-End / PD** | [User Guide](docs/user_guide_en.md) | [用户手册](docs/user_guide_zh.md) | Installation, CLI reference (all 7 commands), LLM `spec.yaml` + `yaml2xlsx`/`xlsx2yaml` + `soc_sdc diff`, hierarchical `SUBSYS -> RAW_IP -> CHIP_TOP` workflow, 8-sheet Excel reference, templates, Cut Profiles, PT/Tempus/Innovus/Vivado integration, `SOC-L01`–`SOC-L15` |
| **Developers / Contributors** | [Developer Guide](docs/dev_guide_en.md) | [开发文档](docs/dev_guide_zh.md) | Module architecture, IR dataclasses, upstream manifest contracts & conservation invariant, 4-anchor state machine, 3-bucket `ClockRelations` solver, 3-dialect factory, Tcl sandbox verifier, extension guides, 14-suite test matrix |

---

## Quick Start

### Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

soc_sdc --version
# soc_sdc 2.0.0
```

### Run in 60 Seconds

```bash
# 1. Initialize a fresh project (choose Excel or LLM-friendly YAML)
soc_sdc init-template --scope chip_top -o work/soc_top_sdc.xlsx
soc_sdc init-template --scope chip_top --format yaml -o work/soc_top_sdc.yaml

# 2. Lint and build the included demo (emits synopsys/, cadence/, vivado/, physical/, audit/)
soc_sdc lint  examples/v2_demo/soc_top_sdc.xlsx --strict
soc_sdc build examples/v2_demo/soc_top_sdc.xlsx -o out/demo_soc --strict

# 3. Convert between Excel and YAML, and generate a Markdown signoff review diff
soc_sdc xlsx2yaml examples/v2_demo/soc_top_sdc.xlsx -o work/soc_top_sdc.yaml
soc_sdc diff examples/v2_demo/soc_top_sdc.xlsx work/soc_top_sdc.yaml --format md -o review_diff.md

# 4. Run the full live 5-CRG x 4-mode + 29-pad Pinmux SoC simulation & 43-test suite
python examples/real_soc_sim/run_real_soc_sim.py
pytest -v
```

---

## Commercial EDA Verification Summary

Validated verbatim against live `soc_crg` (v1.2) + `pinmux_gen` (v1.3) artifacts across a synthesizable 5-CRG SoC top:

| Tool / Flow | Coverage |
| :--- | :--- |
| **Synopsys PrimeTime / DC / FC** | `pin_direction == in && is_clock_pin == false`, `-ignore_clock_latency`, `-asynchronous -allow_paths`, `report_exceptions -ignored` |
| **Cadence Genus / Tempus Stylus / Innovus** | `direction == in && is_clock == false`, `full_name =~ ...` subtree queries, `-master_clock ... -add`, guarded Section 8 (`0` `TCLNL-305`), `report_path_exceptions`, MMMC `set_interactive_constraint_modes` guard |
| **AMD Vivado XDC** | `DIRECTION == IN && !IS_CLOCK`, `NAME =~ ...`, `-datapath_only`, `[llength ...]`, `# Load with: read_xdc -unmanaged <file>` |
| **Python CI Suite** | 14 pytest suites (`43` tests), `tclsh` safe-interpreter verifier, `ruff check` & `ruff format --check` clean |

---

## License

[MIT License](LICENSE) © 2026 NullDEATH☆
