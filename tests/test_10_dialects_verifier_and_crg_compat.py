"""Group 10: Real soc_crg L2 syntax compat, shared_root variants, HIER_VAR, DFT priority, verifier depth."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import openpyxl
import yaml
from soc_sdc.compiler import build_project
from soc_sdc.cut_engine import prune_and_split_crg_core_sdc
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import DFT_MODES, DIALECTS, CrgViewSnapshot
from soc_sdc.verifier import (
    verify_audit_self_check,
    verify_physical_stage,
    verify_static_sdc,
)

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_real_soc_crg_cell_delays_and_l2_hold_stay_in_section7() -> None:
    """Verify exact soc_crg v1.2 _cell_delays() syntax (with elseif CRG_WARN_EMPTY & hold fp) stays in L2."""
    lines = [
        "# @crg_inst_begin top u_top_crg",
        'create_clock -name pll_sys -period 2.0000 -waveform {0.0000 1.0000} [get_pins "u_top_crg/pll_sys"]',
        "# 5. Layer 2 Internal Synchronizer & Shadow Bus Delays (top)",
        'set _sync_cell [get_cells -quiet [list "u_top_crg/u_sync/sync_ff0_q_reg*"]]',
        'set _sync_pins ""',
        "if {[sizeof_collection $_sync_cell] > 0} {",
        '    set _sync_pins [get_pins -quiet -of_objects $_sync_cell -filter "pin_direction == in && is_clock_pin == false"]',
        "}",
        'set _data [get_pins -quiet [list "u_top_crg/u_sync/d_async"]]',
        'if {$_sync_pins ne "" && [sizeof_collection $_sync_pins] > 0 && [sizeof_collection $_data] > 0} {',
        "    set_max_delay 2.0 -ignore_clock_latency -from [get_clocks {pll_sys}] -through $_data -to $_sync_pins",
        '} elseif {![info exists CRG_WARN_EMPTY] || $CRG_WARN_EMPTY} { puts stderr "CRG warning: missing CDC" }',
        "set_false_path -hold -from [get_clocks {pll_sys}] -to $_sync_pins",
        'set _mb_src [get_cells -quiet [list "u_top_crg/u_shadow_src*"]]',
        'set _mb_dst [get_cells -quiet [list "u_top_crg/u_shadow_dst*"]]',
        "if {[sizeof_collection $_mb_src] > 0 && [sizeof_collection $_mb_dst] > 0} {",
        "    set_max_delay 1.6 -ignore_clock_latency -from $_mb_src -to $_mb_dst",
        "}",
        "# 6. Optional Backend Signoff Review Templates (top)",
        "# @crg_inst_end top",
    ]
    res = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top",
        crg_hp="",
        pruned_crgs=set(),
        view=CrgViewSnapshot(name="default"),
        clock_inputs=[],
    )
    body_txt = "\n".join(res.crg_body_lines)
    l2_txt = "\n".join(res.crg_l2_cdc_lines)
    assert "create_clock -name pll_sys" in body_txt
    assert "set_max_delay" not in body_txt
    assert "set_false_path -hold" not in body_txt
    assert "set_max_delay 2.0" in l2_txt
    assert "set_false_path -hold" in l2_txt
    assert "set_max_delay 1.6" in l2_txt


def test_shared_root_port_macro_pin_and_escaped_brackets() -> None:
    """Verify soc_crg commit 2107aa8 shared_root_clocks semantics:
    - target_kind in {port, macro_pin}: preserve original create_clock verbatim while any consumer survives;
      drop & add to pruned_shared_clks when all consumers are pruned.
    - target_kind == crg_pins: re-emit directly from sr['period_ns'] & sr['duty_cycle'] without reverse lookup.
    """
    lines = [
        "# @crg_shared_root_begin clk_port_root",
        "create_clock -name clk_port_root -period 10.0 -waveform {0 5.0} [get_ports clk_port_root]",
        "# @crg_shared_root_end",
        "# @crg_shared_root_begin clk_macro_root",
        'create_clock -name clk_macro_root -period 5.0 -waveform {0 2.5} [get_pins "u_pll_macro/clk_o"]',
        "# @crg_shared_root_end",
        "# @crg_shared_root_begin clk_bus_pin",
        'create_clock -name clk_bus_pin -period 8.0 [get_pins [list "u_a/clk[0]" "u_b/clk[1]"]]',
        "# @crg_shared_root_end",
    ]
    # Intentionally omit clock_periods_ns & clock_inputs to prove period_ns/duty_cycle are read directly from sr
    view = CrgViewSnapshot(
        name="default",
        clock_periods_ns={},
        shared_root_clocks=[
            {
                "clock": "clk_port_root",
                "owner_crg": "a",
                "period_ns": 10.0,
                "duty_cycle": 50.0,
                "target_kind": "port",
                "target": "clk_port_root",
                "pins": [
                    {"crg_id": "a", "rel_pin": "u_a/c"},
                    {"crg_id": "b", "rel_pin": "u_b/c"},
                ],
            },
            {
                "clock": "clk_macro_root",
                "owner_crg": "a",
                "period_ns": 5.0,
                "duty_cycle": 50.0,
                "target_kind": "macro_pin",
                "target": "u_pll_macro/clk_o",
                "pins": [
                    {"crg_id": "a", "rel_pin": "u_a/m"},
                    {"crg_id": "b", "rel_pin": "u_b/m"},
                ],
            },
            {
                "clock": "clk_bus_pin",
                "owner_crg": "a",
                "period_ns": 8.0,
                "duty_cycle": 40.0,
                "target_kind": "crg_pins",
                "pins": [
                    {"crg_id": "a", "rel_pin": "u_a/clk[0]"},
                    {"crg_id": "b", "rel_pin": "u_b/clk[1]"},
                ],
            },
        ],
    )
    # Prune consumer 'a' only -> port & macro_pin preserved verbatim; crg_pins cleanly re-emitted
    res = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top",
        crg_hp="",
        pruned_crgs={"a"},
        view=view,
        clock_inputs=[],
    )
    txt = "\n".join(res.crg_body_lines)
    assert (
        "create_clock -name clk_port_root -period 10.0 -waveform {0 5.0} [get_ports clk_port_root]"
        in txt
    )
    assert (
        'create_clock -name clk_macro_root -period 5.0 -waveform {0 2.5} [get_pins "u_pll_macro/clk_o"]'
        in txt
    )
    assert (
        r'create_clock -name clk_bus_pin -period 8.0000 -waveform {0.0000 3.2000} [get_pins "u_b/clk\[1\]"]'
        in txt
    )
    assert not res.pruned_shared_clks
    assert [r["clock"] for r in res.reemitted_shared_roots] == ["clk_bus_pin"]

    # Prune ALL consumers {'a', 'b'} -> port, macro_pin, and crg_pins all dropped & recorded in pruned_shared_clks
    res_all = prune_and_split_crg_core_sdc(
        lines,
        crg_inst_id="top",
        crg_hp="",
        pruned_crgs={"a", "b"},
        view=view,
        clock_inputs=[],
    )
    assert not any("create_clock " in ln for ln in res_all.crg_body_lines)
    assert res_all.pruned_shared_clks == {
        "clk_port_root",
        "clk_macro_root",
        "clk_bus_pin",
    }


def test_verifier_enforces_dialect_sync_pin_filters(tmp_path: Path) -> None:
    """Verifier rejects swapped Synopsys/Cadence/Vivado get_pins -filter attributes."""
    syn_bad = tmp_path / "syn_bad.sdc"
    syn_bad.write_text(
        'get_pins -quiet -filter "direction == in && is_clock == false" "u_sync/d"\n',
        encoding="utf-8",
    )
    assert not verify_static_sdc(syn_bad, dialect="synopsys").ok
    assert verify_static_sdc(syn_bad, dialect="cadence").ok

    cad_bad = tmp_path / "cad_bad.sdc"
    cad_bad.write_text(
        'get_pins -quiet -filter "pin_direction == in && is_clock_pin == false" "u_sync/d"\n',
        encoding="utf-8",
    )
    assert not verify_static_sdc(cad_bad, dialect="cadence").ok
    assert verify_static_sdc(cad_bad, dialect="synopsys").ok

    viv_bad = tmp_path / "viv_bad.sdc"
    viv_bad.write_text(
        'get_pins -quiet -filter "direction == in && is_clock == false" "u_sync/d"\n',
        encoding="utf-8",
    )
    assert not verify_static_sdc(viv_bad, dialect="vivado").ok


def test_disjoint_mode_macro_clocks_hier_var_ext_dft_and_zero_values(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj, dft_emit_basic_clks=True)

    # Create HIER_VAR RAW_IP under u_npu_sub (should appear in all_rtl, be skipped in tapeout_mix!)
    hv_sdc = proj / "ip_sdc" / "npu_dma.sdc"
    hv_sdc.write_text(
        'set_false_path -from [get_cells -quiet "${DMA_HIER}/cfg_a*"] -to [get_cells -quiet "$DMA_HIER/cfg_b*"]\n',
        encoding="utf-8",
    )

    wb = openpyxl.load_workbook(spec_p)
    # Set strip_internal_anchors=FALSE? No, keep TRUE and test HIER_VAR + EXT_DFT_SDC + zero delays + disjoint mode clocks
    wb["2_Instances"].append(
        [
            "npu_dma",
            "RAW_IP",
            "u_npu_sub/u_dma",
            "",
            "ip_sdc/npu_dma.sdc",
            "HIER_VAR",
            "DMA_HIER",
            "",
            "",
        ]
    )
    wb["2_Instances"].append(
        [
            "ext_dft",
            "EXT_DFT_SDC",
            "",
            "",
            "stuckat_shift:ext_dft/tessent_shift.sdc;mbist:ext_dft/mbist.sdc",
            "",
            "",
            "",
            "",
        ]
    )
    # Disjoint mode periods for same clock name + 40% duty
    wb["3_Macro_Clocks"].append(
        [
            "usb_phy_clk",
            "ddr_phy",
            "PIN",
            "usb_clk_o",
            8.0,
            40.0,
            "dom_usb",
            "LP",
            "ALL",
            "",
        ]
    )
    wb["3_Macro_Clocks"].append(
        [
            "usb_phy_clk",
            "ddr_phy",
            "PIN",
            "usb_clk_o",
            4.0,
            40.0,
            "dom_usb",
            "TURBO",
            "ALL",
            "",
        ]
    )
    # Zero Max_Delay_ns and Min_Delay_ns preserved
    wb["5_IO_Timing"].append(
        [
            "IF_ZERO",
            "GPIO0",
            "OUT",
            "ALL",
            "SYS_SYNC",
            "clk_axi_fab",
            "FALSE",
            0.0,
            0.0,
            "",
            "",
            "",
            "Zero budget",
        ]
    )
    wb.save(spec_p)

    out_dir = tmp_path / "out"
    res = build_project(parse_excel(spec_p), out_dir)
    assert not [i for i in res.lint_issues if i.severity == "ERROR"]
    assert any(i.code == "SOC-DFT-INFO" for i in res.lint_issues)

    # Disjoint mode periods & 40% duty
    lp_sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_lp.sdc"
    ).read_text(encoding="utf-8")
    turbo_sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert (
        "create_clock -name usb_phy_clk -period 8.0000 -waveform {0.0000 3.2000}"
        in lp_sdc
    )
    assert (
        "create_clock -name usb_phy_clk -period 4.0000 -waveform {0.0000 1.6000}"
        in turbo_sdc
    )
    # Zero budgets preserved
    assert "set_output_delay -clock [get_clocks clk_axi_fab] -max 0.0000" in turbo_sdc
    assert "set_output_delay -clock [get_clocks clk_axi_fab] -min 0.0000" in turbo_sdc
    # HIER_VAR expanded in all_rtl, skipped in tapeout_mix (since u_npu_sub=etm)
    assert (
        '"u_npu_sub/u_dma/cfg_a*"' in turbo_sdc
        and '"u_npu_sub/u_dma/cfg_b*"' in turbo_sdc
    )
    mix_sdc = (
        out_dir / "synopsys" / "cuts" / "tapeout_mix" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "u_npu_sub/u_dma" not in mix_sdc

    # Manifest DFT load_order prioritizes EXT_DFT_SDC over basic_clks
    mf = yaml.safe_load(res.manifest_path.read_text(encoding="utf-8"))
    shift_entry = mf["cuts"]["all_rtl"]["dialects"]["synopsys"]["dft_modes"][
        "stuckat_shift"
    ]
    assert shift_entry["dft_clock_files"] == ["ext_dft/tessent_shift.sdc"]
    cap_entry = mf["cuts"]["all_rtl"]["dialects"]["synopsys"]["dft_modes"][
        "stuckat_capture"
    ]
    assert cap_entry["dft_clock_files"] == [
        "synopsys/cuts/all_rtl/dft/basic_clks_stuckat_capture.sdc"
    ]

    # Verify all basic_clks_*.sdc across all 3 dialects in tclsh safe interp
    for d in DIALECTS:
        for dm in DFT_MODES:
            bp = out_dir / d / "cuts" / "all_rtl" / "dft" / f"basic_clks_{dm}.sdc"
            vr = verify_static_sdc(bp)
            assert vr.ok, f"{bp} failed tclsh verify: {vr.errors}"

    # Verify stage_pre_cts.tcl passes WITH clock list and fails WITHOUT clock list
    cl_p = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "clock_lists" / "turbo_clocks.tcl"
    )
    assert verify_physical_stage(res.physical_paths["pre_cts"], cl_p).ok
    assert not verify_static_sdc(res.physical_paths["pre_cts"]).ok
    assert not verify_static_sdc(res.physical_paths["post_cts"]).ok


def test_tempus_branch_and_subsys_all_dialects_in_tclsh(tmp_path: Path) -> None:
    # 1. SUBSYS 3-dialect tclsh verification
    sub_p = tmp_path / "sub.xlsx"
    write_template_excel(sub_p, scope="SUBSYS")
    wb = openpyxl.load_workbook(sub_p)
    wb["3_Macro_Clocks"].append(
        ["clk_i", "", "PORT", "clk_i", 10.0, 50.0, "dom_sub", "ALL", "ALL", ""]
    )
    wb["5_IO_Timing"].append(
        ["BB_1", "IN", "ALL_OTHER", "clk_i", "FALSE", "60%", "0.0", "", "", "ALL", ""]
    )
    wb["5_IO_Timing"].append(
        ["BB_2", "OUT", "ALL_OTHER", "clk_i", "FALSE", "", "", "50%", "0.1", "ALL", ""]
    )
    wb.save(sub_p)

    out_sub = tmp_path / "out_sub"
    build_project(parse_excel(sub_p), out_sub)
    for d in DIALECTS:
        sdc = out_sub / d / "cuts" / "all_rtl" / "modes" / "func_default.sdc"
        vr = verify_static_sdc(sdc)
        assert vr.ok, f"SUBSYS {d} failed tclsh: {vr.errors}"

    # 2. Verify audit script Tempus branch (unset ::synopsys_program_name -> report_exceptions -redundant)
    proj = tmp_path / "proj_t"
    spec_p = build_v2_fixture_workspace(proj)
    out_t = tmp_path / "out_t"
    build_project(parse_excel(spec_p), out_t)
    audit_tcl = out_t / "audit" / "pt_tempus_self_check_all_rtl_turbo.tcl"
    assert verify_audit_self_check(audit_tcl).ok

    tclsh = shutil.which("tclsh")
    assert tclsh is not None
    tempus_driver = (
        "proc get_cells {args} { return [list c1] }\n"
        "proc get_pins {args} { return [list p1] }\n"
        "proc get_ports {args} { return [list pt1] }\n"
        "proc sizeof_collection {c} { return [llength $c] }\n"
        'proc report_exceptions {args} { puts "TEMPUS_RE:$args" }\n'
        'proc check_timing {args} { puts "TEMPUS_CT:$args" }\n'
        f"source {audit_tcl}\n"
    )
    with tempfile.NamedTemporaryFile(
        "w", suffix=".tcl", encoding="utf-8", delete=True
    ) as tf:
        tf.write(tempus_driver)
        tf.flush()
        proc = subprocess.run(
            [tclsh, tf.name],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr
    assert "TEMPUS_RE:-redundant" in proc.stdout
    assert "PASS:" in proc.stdout

    # 3. Verify Tempus 25.13 Stylus branch (report_path_exceptions + Cadence filter, no report_exceptions)
    stylus_driver = (
        "proc get_cells {args} { return [list c1] }\n"
        "proc get_pins {args} {\n"
        '    set fidx [lsearch -exact $args "-filter"]\n'
        "    if {$fidx >= 0} {\n"
        "        set fe [lindex $args [expr {$fidx + 1}]]\n"
        '        if {[string match "*pin_direction*" $fe] || [string match "*is_clock_pin*" $fe]} {\n'
        '            error "TIM-234: Synopsys filter leaked into Tempus Stylus: $fe"\n'
        "        }\n"
        "    }\n"
        "    return [list p1]\n"
        "}\n"
        "proc get_ports {args} { return [list pt1] }\n"
        "proc sizeof_collection {c} { return [llength $c] }\n"
        'proc report_path_exceptions {args} { puts "TEMPUS_STYLUS_RPE" }\n'
        'proc check_timing {args} { puts "TEMPUS_CT:$args" }\n'
        f"source {audit_tcl}\n"
    )
    with tempfile.NamedTemporaryFile(
        "w", suffix=".tcl", encoding="utf-8", delete=True
    ) as tf:
        tf.write(stylus_driver)
        tf.flush()
        proc_st = subprocess.run(
            [tclsh, tf.name],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
    assert proc_st.returncode == 0, proc_st.stderr
    assert "TEMPUS_STYLUS_RPE" in proc_st.stdout
    assert "PASS:" in proc_st.stdout


def test_commercial_eda_audit_regressions_p0_p1_p2(tmp_path: Path) -> None:
    """Regression tests for all commercial EDA audit fixes (P0-1..3, P1-1..3, P2-2)."""
    from soc_sdc.audit import generate_self_check_script
    from soc_sdc.model import AuditCheckItem
    from soc_sdc.raw_importer import import_raw_sdc

    # P0-1 & P2-2: Verifier rejects create_generated_clock -master_clock without -add
    bad_gen = tmp_path / "bad_gen.sdc"
    bad_gen.write_text(
        "create_clock -name clk_a -period 10.0 [get_ports clk_a]\n"
        "create_generated_clock -name clk_b -source [get_ports clk_a] -master_clock [get_clocks clk_a] -divide_by 1 [get_ports clk_b]\n",
        encoding="utf-8",
    )
    assert not verify_static_sdc(bad_gen).ok

    # P0-2 & P2-2: Verifier rejects get_cells -hier with slash-delimited positional pattern
    bad_hier = tmp_path / "bad_hier.sdc"
    bad_hier.write_text(
        'get_cells -quiet -hier "u_ddr_ctrl/u_afifo/*"\n', encoding="utf-8"
    )
    assert not verify_static_sdc(bad_hier).ok
    ok_hier = tmp_path / "ok_hier.sdc"
    ok_hier.write_text(
        'get_cells -quiet -hier -filter "full_name =~ u_ddr_ctrl/u_afifo/* && is_sequential == true"\n'
        'get_cells -quiet "u_ddr_ctrl/u_static_cfg*"\n',
        encoding="utf-8",
    )
    assert verify_static_sdc(ok_hier).ok

    # P0-3: import-raw-sdc preserves nested [list ...] and balanced Tcl brackets
    raw_src = tmp_path / "vendor.sdc"
    raw_src.write_text(
        'set_false_path -from [get_pins -hier {u_csr/reg[0]/Q}] -to [get_cells [list "u_sync/ff_reg*" "u_sync/ff2_reg[1]"]]\n'
        'set_max_delay 2.0 -to [get_pins -of_objects [get_cells "u_sub/ff_reg*"] -filter {direction == in}]\n',
        encoding="utf-8",
    )
    conv_p = tmp_path / "vendor_hier.sdc"
    conv_txt, fixmes = import_raw_sdc(raw_src, "u_peri_sub/u_vendor", out_path=conv_p)
    assert fixmes == 0
    assert r'"u_peri_sub/u_vendor/\]"' not in conv_txt
    assert (
        r'[get_cells [list "u_peri_sub/u_vendor/u_sync/ff_reg*" "u_peri_sub/u_vendor/u_sync/ff2_reg\[1\]"]]'
        in conv_txt
    )
    assert r'[get_cells "u_peri_sub/u_vendor/u_sub/ff_reg*"]' in conv_txt
    # Verify converted Tcl parses and executes cleanly in tclsh
    assert verify_static_sdc(conv_p, strict_clocks=False).ok

    # P0-1, P0-2, P1-1, P1-3 end-to-end check on compiled SDCs across all 3 dialects
    proj = tmp_path / "eda_proj"
    spec_p = build_v2_fixture_workspace(proj)
    wb = openpyxl.load_workbook(spec_p)
    wb["6_CDC"].append(
        [
            "CDC_DMUX_TST",
            "INST",
            "ALL",
            "INTERNAL",
            "clk_axi_fab",
            "ddr_dfi_clk",
            "DMUX_DATA",
            "u_pmu/u_dmux_data",
            2,
            0.8,
            None,
            "qa",
            "DMUX test",
        ]
    )
    wb["6_CDC"].append(
        [
            "CDC_QS_TST",
            "INST",
            "ALL",
            "INTERNAL",
            "clk_axi_fab",
            "ddr_dfi_clk",
            "QUASI_STATIC",
            "u_ddr/u_static_cfg",
            2,
            None,
            None,
            "qa",
            "QS test",
        ]
    )
    wb.save(spec_p)
    out_d = tmp_path / "eda_out"
    build_project(parse_excel(spec_p), out_d)

    for dname in DIALECTS:
        txt = (
            out_d / dname / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
        ).read_text(encoding="utf-8")
        # P0-1: Section 5 create_generated_clock has -add
        assert (
            "-master_clock [get_clocks peri_clk_spi0] -divide_by 1 -add [get_ports PAD_SPI0_SCLK]"
            in txt
        )
        # P0-2: CLKEN & BRIDGE use full_name / NAME filter, QUASI_STATIC omits -hier
        fname_attr = "NAME" if dname == "vivado" else "full_name"
        assert f"{fname_attr} =~ u_ddr_ctrl/u_afifo/*mem_reg*" in txt
        assert f"{fname_attr} =~ u_cpu_sub/u_cluster0/u_core0/u_core0_dbg/*" in txt
        assert '[get_cells -quiet "u_ddr/u_static_cfg*"]' in txt
        # P1-1: DMUX_DATA uses get_cells + get_pins -of_objects
        assert '[get_cells -quiet "u_pmu/u_dmux_data*"]' in txt
        assert "get_pins -quiet -of_objects $_cdc_icell_" in txt
        # P1-3: Section 8 exceptions (including FILE/RAW_SDC) guard netlist targets against TCLNL-305
        assert "set _ex_from_" in txt
        assert verify_static_sdc(
            out_d / dname / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
        ).ok

    # P1-2: Audit script dynamically switches sync pin filter between PrimeTime and Tempus Stylus
    sc_txt = generate_self_check_script(
        "all_rtl",
        "TURBO",
        [
            AuditCheckItem(
                "R1",
                "CDC",
                '[get_pins -quiet -filter "pin_direction == in && is_clock_pin == false" "u_a/d"]',
                "test",
            )
        ],
    )
    sc_p = tmp_path / "sc_dual.tcl"
    sc_p.write_text(sc_txt, encoding="utf-8")
    tclsh = shutil.which("tclsh")
    assert tclsh is not None
    for is_pt, expected_sub in (
        (True, "pin_direction == in && is_clock_pin == false"),
        (False, "direction == in && is_clock == false"),
    ):
        drv = (
            ("set ::synopsys_program_name pt_shell\n" if is_pt else "")
            + 'proc get_pins {args} { puts "PIN_ARGS:$args"; return [list p1] }\n'
            + "proc sizeof_collection {c} { return [llength $c] }\n"
            + (
                'proc report_exceptions {args} { puts "PT_RE:$args" }\n'
                if is_pt
                else 'proc report_path_exceptions {args} { puts "STYLUS_RPE" }\n'
            )
            + "proc check_timing {args} {}\n"
            + f"source {sc_p}\n"
        )
        with tempfile.NamedTemporaryFile(
            "w", suffix=".tcl", encoding="utf-8", delete=True
        ) as tf:
            tf.write(drv)
            tf.flush()
            p = subprocess.run(
                [tclsh, tf.name],
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
        assert p.returncode == 0, p.stderr
        assert expected_sub in p.stdout
        assert ("PT_RE:-ignored" if is_pt else "STYLUS_RPE") in p.stdout


def test_round2_innovus_mmmc_physical_stages_and_semicolon_pads(tmp_path: Path) -> None:
    """Regression tests for SDC-R2-1 (Innovus MMMC interactive guard) & SDC-R2-2 (';' pad split + metachar lint)."""
    proj = tmp_path / "r2_proj"
    spec_p = build_v2_fixture_workspace(proj)
    wb = openpyxl.load_workbook(spec_p)
    # Semicolon-separated Signal_or_Pad (matching 4_Links style)
    wb["5_IO_Timing"].append(
        [
            "IF_SEMI_PADS",
            "PAD_GPIO0; SPI0_MISO",
            "OUT",
            "ALL",
            "SYS_SYNC",
            "clk_axi_fab",
            "FALSE",
            1.5,
            0.2,
            "",
            "",
            "",
            "Semicolon separated pads",
        ]
    )
    wb.save(spec_p)

    out_d = tmp_path / "r2_out"
    res = build_project(parse_excel(spec_p), out_d)
    errs = [i for i in res.lint_issues if i.severity == "ERROR"]
    assert not errs, [e.format_line() for e in errs]

    # SDC-R2-2: No ';' leaks into [get_ports [list ...]] across all 3 dialects
    for dname in DIALECTS:
        sdc_p = out_d / dname / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
        txt = sdc_p.read_text(encoding="utf-8")
        assert "[get_ports [list PAD_GPIO0 PAD_SPI0_MISO_B]]" in txt
        assert "PAD_GPIO0;" not in txt
        assert verify_static_sdc(sdc_p).ok

    # SDC-R2-2 negative: Tcl metacharacter in Signal_or_Pad rejected by SOC-L03
    spec_bad = tmp_path / "r2_bad"
    bad_p = build_v2_fixture_workspace(spec_bad)
    wb_bad = openpyxl.load_workbook(bad_p)
    wb_bad["5_IO_Timing"].append(
        [
            "IF_BAD_META",
            "PAD_GPIO0$bad",
            "IN",
            "ALL",
            "ASYNC",
            "",
            "FALSE",
            None,
            None,
            "",
            "",
            "",
            "Bad metachar",
        ]
    )
    wb_bad.save(bad_p)
    res_bad = build_project(parse_excel(bad_p), tmp_path / "r2_bad_out")
    assert any(
        i.code == "SOC-L03" and "metacharacter" in i.message
        for i in res_bad.lint_issues
    )

    # SDC-R2-1: Mock Innovus 25.11 Stylus MMMC where SDC commands fail with TCLCMD-1048 unless
    # set_interactive_constraint_modes is non-empty, then verify restore to {} and preservation of pre-set mode.
    tclsh = shutil.which("tclsh")
    assert tclsh is not None
    cl_p = out_d / "cadence" / "cuts" / "all_rtl" / "clock_lists" / "turbo_clocks.tcl"
    for stage_key in ("pre_cts", "post_cts"):
        stage_p = res.physical_paths[stage_key]
        innovus_driver = (
            "set ::_icm {}\n"
            "set ::_icm_history {}\n"
            "proc all_constraint_modes {args} { return [list cm_func_nom cm_func_turbo] }\n"
            "proc get_interactive_constraint_modes {} { return $::_icm }\n"
            "proc set_interactive_constraint_modes {modes} { set ::_icm $modes; lappend ::_icm_history $modes }\n"
            "proc get_clocks {args} { return [lindex $args end] }\n"
            "proc _check_icm {} {\n"
            '    if {[llength $::_icm] == 0} { error "TCLCMD-1048: no interactive constraint mode enabled" }\n'
            "}\n"
            "proc set_clock_latency {args} { _check_icm }\n"
            "proc set_clock_transition {args} { _check_icm }\n"
            "proc set_propagated_clock {args} { _check_icm }\n"
            f"source {cl_p}\n"
            f"source {stage_p}\n"
            'puts "AFTER_DEFAULT_ICM:$::_icm|HIST:$::_icm_history"\n'
            "# Now pre-enable a mode; sourcing must NOT overwrite or clear it\n"
            "set ::_icm [list cm_user_custom]\n"
            "set ::_icm_history {}\n"
            f"source {stage_p}\n"
            'puts "AFTER_PRESET_ICM:$::_icm|HIST:$::_icm_history"\n'
        )
        with tempfile.NamedTemporaryFile(
            "w", suffix=".tcl", encoding="utf-8", delete=True
        ) as tf:
            tf.write(innovus_driver)
            tf.flush()
            p = subprocess.run(
                [tclsh, tf.name],
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
        assert p.returncode == 0, f"{stage_key} failed Innovus MMMC mock: {p.stderr}"
        assert "AFTER_DEFAULT_ICM:|HIST:{cm_func_nom cm_func_turbo} {}" in p.stdout
        assert "AFTER_PRESET_ICM:cm_user_custom|HIST:" in p.stdout
