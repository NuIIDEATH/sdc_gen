# `soc_sdc` v2.0 Developer Guide

<p>
  <strong>English</strong> · <a href="dev_guide_zh.md">简体中文</a> ·
  <a href="../README.md">README</a> · <a href="user_guide_en.md">User Guide</a>
</p>

This guide documents the internal architecture, core invariants, algorithms, extension points, and verification strategy of `soc_sdc` v2.0 for contributors and EDA tool maintainers.

---

## Table of Contents

1. [Design Principles & Non-Negotiable Invariants](#1-design-principles--non-negotiable-invariants)
2. [Repository & Module Architecture](#2-repository--module-architecture)
3. [Data Model & Input Pipeline (`model.py`, `excel_io.py`, `yaml_io.py`, `text_rules.py`)](#3-data-model--input-pipeline)
4. [Upstream Contract Layer (`upstream.py`)](#4-upstream-contract-layer-upstreampy)
5. [Any-Depth Cut Engine & 4-Anchor State Machine (`cut_engine.py`)](#5-any-depth-cut-engine--4-anchor-state-machine-cut_enginepy)
6. [Pure-Python 3-Bucket `ClockRelations` Solver (`domain_solver.py`)](#6-pure-python-3-bucket-clockrelations-solver-domain_solverpy)
7. [Three-Dialect Factory (`dialects.py`)](#7-three-dialect-factory-dialectspy)
8. [9-Section Compiler & DFT Orchestrator (`compiler.py`)](#8-9-section-compiler--dft-orchestrator-compilerpy)
9. [Offline Raw SDC Importer (`raw_importer.py`)](#9-offline-raw-sdc-importer-raw_importerpy)
10. [Semantic Review Diff Engine (`diff_tool.py`)](#10-semantic-review-diff-engine-diff_toolpy)
11. [Static Linter, Audit Pack & Tcl Sandbox Verifier (`linter.py`, `audit.py`, `verifier.py`)](#11-static-linter-audit-pack--tcl-sandbox-verifier)
12. [Extension Recipes (Adding Templates, Linter Rules, or Dialects)](#12-extension-recipes)
13. [Development Workflow & Test Matrix](#13-development-workflow--test-matrix)

---

## 1. Design Principles & Non-Negotiable Invariants

1. **Zero Runtime Tcl**: No emitted `.sdc` may contain `proc `, `::SOC_`, `::CRG_`, `$_view`, `switch `, `foreach `, or `current_instance` (enforced post-emit by `SOC-L15`).
2. **Deterministic Byte-Identical Outputs**: All dict/set iterations affecting emitted text use insertion-ordered or sorted traversal. Running `build` twice on identical inputs produces byte-identical `.sdc`, `manifest.yaml`, and `audit/` outputs.
3. **Upstream Conservation Invariant**: Every loaded `soc_crg` v1.2 view must satisfy:
   $$\left(\bigcup_{c} \text{inst\_clocks}[c]\right) \cup \text{external\_boundary\_clocks} \cup \{s.\text{clock} \mid s \in \text{shared\_root\_clocks}\} = \bigcup_{d} \text{domains}[d]$$
   Violations abort immediately during `load_crg_manifest()`.
4. **Strict Layer 1 → Layer 2 Ordering**: Global `set_clock_groups` and Layer 1 `set_max_delay` always live in **Section 6**; all Layer 2 CDC (surviving CRG internal synchronizers, surviving cross-CRG `hw_req`, `EXT_HW_REQ`, `GLOBAL`/`BRIDGE`/`INST`, and `CLKEN`) live strictly in **Section 7**.
5. **Commercial EDA Portability**:
   - Synopsys pin filters use `pin_direction == in && is_clock_pin == false`.
   - Cadence pin filters use `direction == in && is_clock == false` (avoiding Tempus `TIM-234`).
   - Hierarchical cell subtrees use `get_cells -quiet -hier -filter "full_name =~ ..."` (`NAME =~ ...` in Vivado)—never `get_cells -hier "a/b/*"`.
   - `create_generated_clock` with `-master_clock` always includes `-add` (avoiding Genus `SDC-204` / Tempus `TCLCMD-394`).
   - Section 8 netlist exceptions are always collection-guarded (avoiding Tempus `TCLNL-305`).

---

## 2. Repository & Module Architecture

![soc_sdc v2.0 Architecture Pipeline](assets/architecture_pipeline.png)

```text
tools/soc_sdc/
├── __init__.py          # Package version (__version__ = "2.0.0")
├── cli.py               # Argument parser & 7 subcommand handlers
├── model.py             # Strong dataclasses, path normalizers, escaping helpers
├── text_rules.py        # cuts.yaml, cdc_rules.yaml, exceptions/*.sdc parsers & scaffolds
├── excel_io.py          # 8-sheet openpyxl template generator, parser, and spec writer
├── yaml_io.py           # Schema v2.0 YAML spec parser/writer, load_spec(), yaml2xlsx/xlsx2yaml
├── upstream.py          # soc_crg v1.2, pinmux_gen v1.3, SubsysHandoff v2.0 loaders & flatteners
├── cut_engine.py        # Physical tree DFS, 4-anchor CRG state machine, two-bucket split, SOC-L13
├── domain_solver.py     # Pure-Python 3-bucket ClockRelations solver
├── dialects.py          # Synopsys / Cadence / Vivado DialectSpec syntax factory
├── compiler.py          # 9-section mode compiler, 5-mode DFT compiler, physical skeletons, manifest
├── raw_importer.py      # Balanced Tcl tokenizer + offline RAW_IP prefixer & FIXME scanner
├── diff_tool.py         # Key-aligned Spec diff & Build diff (text / md / json)
├── linter.py            # SOC-L01..SOC-L15 static signoff engine
├── audit.py             # signoff_audit_report.md & PT/Tempus Stylus/Legacy self-check emitter
├── verifier.py          # Safe tclsh interpreter sandbox with real-EDA syntax assertions
└── templates/
    ├── cdc/             # 5 built-in CDC templates (.tcl)
    └── io/              # 4 built-in I/O templates (.sdc)
```

### Dependency Flow (Acyclic)

```text
cli.py
 ├── yaml_io.py ──► excel_io.py ──► text_rules.py ──► model.py
 ├── diff_tool.py ─► yaml_io.py
 ├── raw_importer.py ───────────────────────────────► model.py
 └── compiler.py
      ├── upstream.py ──────────────────────────────► model.py
      ├── cut_engine.py ──► upstream.py
      ├── domain_solver.py
      ├── dialects.py
      ├── linter.py
      └── audit.py
```

---

## 3. Data Model & Input Pipeline

- **`model.py`**: Defines all immutable/typed IR dataclasses (`OverviewConfig`, `ModeRow`, `InstanceSpec`, `MacroClockSpec`, `LinkSpec`, `BoundaryBudgetSpec`, `PadInterfaceSpec`, `CdcRuleSpec`, `ExceptionSpec`, `ClockGroupRuleSpec`, `SocSdcSpec`, `UpstreamCrgManifest`, `UpstreamPinmuxManifest`, `SubsysHandoff`, `BuildResult`) and path utilities (`norm_hier`, `join_hier`, `hier_prefix`, `is_within`, `escape_tcl_brackets`).
- **Dual-Format Lossless Symmetry**:
  - `excel_io.parse_excel(path, *, expand_includes=True)` and `yaml_io.parse_yaml_spec(path, *, expand_includes=True)` both yield an identical `SocSdcSpec`.
  - When `expand_includes=False` (default for `yaml2xlsx` and `xlsx2yaml`), `6_CDC` `INCLUDE` rows and `7_Exceptions` `FILE` rows are retained as raw reference records rather than inlined.
  - Numeric parsing (`_cell_float_opt` / `_float_opt`) checks `is None` explicitly so legitimate `0` and `0.0` values are never overwritten by defaults.
- **`yaml_io.load_spec(path, *, expand_includes=True)`**: Single entry point used by `cli.py` and `diff_tool.py`, dispatching on `.yaml`/`.yml` vs `.xlsx`/`.xlsm`.

---

## 4. Upstream Contract Layer (`upstream.py`)

### `soc_crg` v1.2+ Consumer
- Loads `artifacts.sdc.dialects.<synopsys|cadence|vivado>.modes.<default|mode>.core` and `dft_modes.<m>` (strictly ignoring `standalone` files).
- Verifies the view-level conservation invariant in `_verify_crg_conservation()`.
- `load_and_strip_crg_sdc()` strips `# @crg_preamble_begin`..`# @crg_preamble_end` and `# @crg_epilogue` (plus trailing `unset`), substitutes `${_crg_hp}` and `${_crg_blk_hp}` literally, and asserts zero `${_crg_` residual tokens.

### `pinmux_gen` v1.3+ Consumer
- Loads `scenario_selections.<sc>.pads`, `in_muxes`, `signal_to_pads`, `padring.inst_name`, and `artifacts.sdc`.
- `expand_pinmux_sdc()` strips `# @pinmux_preamble_begin/end` and `# @pinmux_epilogue`, substitutes `${_pmx_hp}` and `${_pmx_padring}`, and asserts zero `${_pmx_` residual tokens.
- `resolve_pinmux_signal(mf, scenario, sig)` resolves direct pad names (`DIRECT_PAD`), single/broadcast logical signals, and multi-source input muxes (`in_muxes` disambiguation; blocked paths return an error for `SOC-L03`).

### `SubsysHandoff` v2.0
- `load_subsys_handoff()` / `dump_subsys_handoff()` serialize strictly Self-Only layers. Relative paths to `RAW_IP` SDCs and child handoffs are rebased via `os.path.relpath` to the handoff YAML's parent directory.

---

## 5. Any-Depth Cut Engine & 4-Anchor State Machine (`cut_engine.py`)

![Cut Profile Pruning Flow](assets/cut_pruning_flow.png)

1. **Physical Tree DFS (`collect_active_scope`)**:
   - Validates `Parent_Inst` existence, path prefix nesting, and acyclicity (`SOC-L08`).
   - Resolves node view (`rtl` / `ilm` / `etm`) with precedence: `overrides[abs_hier]` > `overrides[inst_id]` > `Default_Cut` (unless `force_default`) > `cut_profile.default_view`.
   - Accumulates `ActiveScope` (rebased relative rules, surviving macros/RAW_IPs, `etm_partitions`, `partition_views`).
2. **CRG Pruning (`identify_pruned_crgs`)**: Any CRG instance whose `join_hier(crg_container_hier, info.rel_hier)` satisfies `is_within(path, ep)` for any `ep in etm_partitions` is added to `pruned_crgs`.
3. **4-Anchor State Machine (`prune_and_split_crg_core_sdc`)**:
   - Tracks `inst_cid`, `in_ext_depth` (allowing single-block `@crg_ext_root` nested inside `@crg_inst`), `in_shared_clk`, `cross_hdr`, `in_l2_section`, and `l2_brace_depth`.
   - Splits surviving `@crg_inst` blocks into **Bucket A (`crg_body_lines` → Section 3)** and **Bucket B (`crg_l2_cdc_lines` → Section 7)**.
   - Handles `@crg_shared_root` per `soc_crg` commit `2107aa8`:
     - `0` surviving pins → drop & add to `pruned_shared_clks`.
     - `target_kind in {"port", "macro_pin"}` with `>= 1` surviving consumer → keep original block verbatim.
     - `target_kind == "crg_pins"` with `>= 1` surviving consumer → clean literal re-emit using `sr["period_ns"]` & `sr["duty_cycle"]` (escaped brackets; single pin without `[list ...]`).
   - Handles `@crg_hw_req_cross`: if `dst_c` pruned → drop; if only `src_c` pruned → drop & append to `dynamically_downgraded_hw_reqs`; if both survive → route to `crg_l2_cdc_lines`.
   - Raises `ValueError` on malformed/unclosed/nested `@crg_inst` anchors.
4. **ETM Reverse Clock-Out (`check_etm_reverse_clockout`)**: Checks `drives_clocks` on each pruned CRG where `is_shared_root == False` and `dst_crg not in pruned_crgs`; emits `SOC-L13 ERROR` unless a matching replacement exists in `3_Macro_Clocks`.

---

## 6. Pure-Python 3-Bucket `ClockRelations` Solver (`domain_solver.py`)

Replaces legacy runtime Tcl graph solvers with a deterministic pure-Python 3-bucket algorithm:
1. Prunes `pruned_clks` from CRG `domains`, `exclusive_pairs` (dropping groups with `< 2` surviving branches), `explicit_async_pairs`, and `clock_sources`.
2. Merges surviving `3_Macro_Clocks`, Section 4 virtual clocks, and Section 5 derived I/O clocks.
3. Applies `8_Clock_Groups`: transitive union-find for `SYNC_MERGE`, followed by additional `ASYNC` / `PHYS_EXCL` / `LOG_EXCL` rules.
4. Computes minimal `-asynchronous` clock groups covering every async non-exclusive clock pair **exactly once** without accidentally cutting across `-physically_exclusive` / `-logically_exclusive` branches (verified by randomized property tests in `test_13`).

---

## 7. Three-Dialect Factory (`dialects.py`)

All syntax differences are centralized in frozen `DialectSpec` records (`synopsys`, `cadence`, `vivado`):

| Field / Helper | `synopsys` | `cadence` | `vivado` |
| :--- | :--- | :--- | :--- |
| `emit_async_clock_group` | `True` | `True` | `False` |
| `opt_max_delay` | `-ignore_clock_latency` | `-ignore_clock_latency` | `-datapath_only` |
| `emit_async_hold_fp` | `True` | `True` | `False` |
| `filter_sync_in` | `pin_direction == in && is_clock_pin == false` | `direction == in && is_clock == false` | `DIRECTION == IN && !IS_CLOCK` |
| `filter_seq` | `is_sequential == true` | `is_sequential == true` | `IS_SEQUENTIAL` |
| `full_name_attr` | `full_name` | `full_name` | `NAME` |
| `ref_attr` | `ref_name` | `ref_name` | `REF_NAME` |
| `sizeof` | `sizeof_collection` | `sizeof_collection` | `llength` |
| `cell_subtree_expr()` | `full_name =~ ...` | `full_name =~ ...` | `NAME =~ ...` |

---

## 8. 9-Section Compiler & DFT Orchestrator (`compiler.py`)

- **`_compile_func_mode()`**: Assembles Sections 1–9 strictly in order.
  - **Single-bit `EXT_HW_REQ` (`_emit_ext_hw_req`)**: Consumes `hw.is_vector`, `hw.bit_index`, `hw.data_pin_suffixes`, and `hw.sync_inst_variants` from the CRG manifest to emit exact `gen_sync_bit[<bit>]` 4-variant cell patterns (or 6-variant scalar patterns) with escaped brackets. Skips same-domain or exclusive pairs cleanly.
  - **`CLKEN` (`_emit_clken_mcp`)**: Emits `dialect.cell_subtree_expr(esc_pats, seq_only=True)` + 4-line MCP (data `ratio`/`ratio-1`, enable `-through` `1`/`0`).
  - **Section 8 Guarding**: Wraps both structured (`FP`/`MCP`/`CASE`) and single-line `RAW_SDC`/`FILE` exceptions (`_guard_raw_sdc_exception` with balanced bracket extraction) in non-empty collection guards so Tempus never hits `TCLNL-305`.
- **`_compile_dft_mode()`**: Flattens Pinmux DFT case + pruned CRG DFT case, strips `# @dft_scan_en` when `dft_no_scan_en=TRUE`, hard-asserts zero `create_clock`/`create_generated_clock`/`set_clock_groups` in `case_<m>.sdc`, and optionally emits isolated `basic_clks_<m>.sdc`.
- **`_write_physical_skeletons()`**: Wraps `stage_pre_cts.tcl` and `stage_post_cts.tcl` in `_wrap_innovus_mmmc_guard()` supporting Innovus Legacy (`get_interactive_constraint_modes`) and Stylus Common UI (`get_db interactive_constraint_modes`).

---

## 9. Offline Raw SDC Importer (`raw_importer.py`)

- `_rewrite_get_calls_balanced()` locates `[get_pins|get_cells|get_nets ...]` using quote/brace/escape-aware balanced bracket scanning.
- `_tokenize_tcl_args()` properly tokenizes nested `[list ...]` and nested `[get_* ...]` passed to `-of_objects`, prefixing only relative path tokens while preserving flags, `-filter`, `$vars`, and balanced brackets.
- Flags 13 dangerous cross-scope patterns with `# FIXME_REVIEW [...]` above the offending line.

---

## 10. Semantic Review Diff Engine (`diff_tool.py`)

- **`diff_spec_objects()` / `diff_specs()`**: Serializes both specs via `spec_to_yaml_dict()`, aligns every section by logical primary key (disambiguating duplicates with `#2`, `#3`), computes field-level deltas (`FieldDelta`), classifies `HIGH`/`MEDIUM`/`LOW` impact, and attaches review hints (`SOC-L07` / `SOC-L05`).
- **`diff_builds()`**: Auto-detects build directories via `manifest.yaml`, compares cut metadata and DFT `load_order`, compares `clock_lists/` as sets per Tcl variable (`_diff_clock_list_lines`), and runs order-stable multiset diffs across functional and DFT `.sdc` files with per-command summary counts.
- **`format_diff_text()` / `format_diff_markdown()` / `format_diff_json()`**: Clean renderers for terminals, GitHub PRs, and CI bots.

---

## 11. Static Linter, Audit Pack & Tcl Sandbox Verifier

- **`linter.py`**: Runs `SOC-L01`–`SOC-L15`, including path-segment overlap matching (`SOC-L05`), cross-voltage checks across scalar and `StitchedSoc` `sub_modes` (`SOC-L09`), Tcl metacharacter checks in `5_IO_Timing` (`SOC-L03`), and post-emit static cleanliness scanning (`SOC-L15`).
- **`audit.py`**: Generates `signoff_audit_report.md` and `pt_tempus_self_check_<cut>_<mode>.tcl` with runtime PrimeTime vs. Tempus Stylus (`report_path_exceptions`) vs. Tempus Legacy (`report_exceptions -redundant`) branching and dynamic `_soc_sync_pin_filter` substitution.
- **`verifier.py`**: Executes emitted `.sdc`, `physical/stage_*.tcl`, and `audit/pt_tempus_self_check_*.tcl` inside `tclsh`'s `interp create -safe` with strict assertions:
  - Undefined clock check (`strict_clocks=True`)
  - Dialect-specific `get_pins -filter` attribute validation (Synopsys vs Cadence TIM-234 vs Vivado)
  - `create_generated_clock` rejecting `-master_clock` without `-add` (`SDC-204` / `TCLCMD-394`)
  - `get_cells` rejecting `-hier` with slash-delimited positional patterns

---

## 12. Extension Recipes

### Adding a New Built-In CDC or I/O Template
1. Drop a `.tcl` file in `tools/soc_sdc/templates/cdc/` or `.sdc` file in `tools/soc_sdc/templates/io/`.
2. Use only the documented compile-time placeholders (`${INST_HIER}`, `${FULL_NAME_ATTR}`, `${FILTER_SYNC_IN}`, `${FILTER_SEQ}`, `${OPT_MAX_DELAY}`, `${SIZEOF}`, `${T_MIN}`, `${T_BUS}`, etc.)—never runtime `proc` or `::SOC_*`.
3. Add the template name to `tests/test_11_templates_solver_cli_roundtrip.py` to verify zero leftover placeholders and `tclsh` pass across all 3 dialects.

### Adding a New Linter Rule
1. Add `_check_lXX_...()` in `tools/soc_sdc/linter.py` and invoke it from `run_static_lint()`.
2. If it should escalate under `--strict`, add its code to the `strict` check in `run_static_lint()`.
3. Add both positive and negative test cases in `tests/`.

### Adding a New Dialect
1. Add the dialect name to `DIALECTS` in `tools/soc_sdc/model.py`.
2. Add its `DialectSpec` entry to `_SPECS` in `tools/soc_sdc/dialects.py`.
3. Add dialect-specific `get_pins -filter` validation in `tools/soc_sdc/verifier.py`.

---

## 13. Development Workflow & Test Matrix

### Quality Gates (Run Before Every Commit)

```bash
# 1. Lint & format check (zero warnings / zero diffs)
ruff check tools tests examples/build_examples.py examples/real_soc_sim/run_real_soc_sim.py
ruff format --check tools tests examples/build_examples.py examples/real_soc_sim/run_real_soc_sim.py

# 2. Full 14-suite pytest matrix (43 tests)
pytest -v

# 3. Live multi-tool SoC simulation
python examples/real_soc_sim/run_real_soc_sim.py
```

### Automated Test Matrix (`tests/test_01` – `test_14`)

| Suite | Focus |
| :--- | :--- |
| `test_01_e2e_crg_pinmux.py` | 3-dialect build from 5-CRG × 4-mode + Pinmux `in_muxes` + derived I/O clock |
| `test_02_cut_engine_anchors.py` | `tapeout_mix` nested pruning, L2 ordering after Section 6, nested `@crg_ext_root` |
| `test_03_shared_root_and_etm_clockout.py` | `shared_root_clocks` re-emission & all-pruned drop, `SOC-L13` negative/positive |
| `test_04_hw_req_and_clken.py` | `HW_REQ` same-CRG dup, cross-CRG dynamic downgrade, vector `bit_index`, same-domain skip |
| `test_05_static_and_dialects.py` | Zero runtime Tcl scan & full Synopsys/Cadence/Vivado syntax matrix |
| `test_06_dft_raw_and_linter.py` | DFT `dft_no_scan_en`, `basic_clks` isolation, `import-raw-sdc`, `SOC-L05`/`L10`/`L14` |
| `test_07_tcl_verifier_and_audit.py` | `tclsh` sandbox on all dialects + `stage_post_cts` VCLK exclusion + audit self-check |
| `test_08_subsys_text_rules_and_linter_full.py` | `SUBSYS` build/handoff, text rules, CLI `--cut`, remaining linter rules |
| `test_09_edge_cases_and_stress.py` | Conservation invariant, Pinmux edge cases, 3-level hierarchy, `CLKEN`/`EXT_HW_REQ` corners |
| `test_10_dialects_verifier_and_crg_compat.py` | Real `soc_crg` L2 syntax, `port`/`macro_pin` shared roots, commercial EDA P0/P1/P2 & R2 regressions |
| `test_11_templates_solver_cli_roundtrip.py` | All 9 built-in templates, malformed anchor errors, 3-bucket solver edge cases, real handoff roundtrip |
| `test_12_real_soc_integration.py` | Live 5-CRG + 29-pad Pinmux 168-SDC full-feature integration & `tclsh` verification |
| `test_13_strict_stress_and_property_tests.py` | 20 random graph property tests, 168-SDC strict clock existence, 12-CRG/96-clock scale test |
| `test_14_yaml_ir_and_review_diff.py` | Lossless `xlsx <-> yaml` roundtrip, `--inline`, LLM aliases, Spec/Build review diff (`text`/`md`/`json`) |
