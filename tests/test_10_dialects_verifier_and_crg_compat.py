"""Group 10: Real soc_crg L2 syntax compat, shared_root variants, HIER_VAR, DFT priority, verifier depth."""

from __future__ import annotations

from pathlib import Path
import subprocess
import shutil
import tempfile

import openpyxl
import yaml

from soc_sdc.compiler import build_project
from soc_sdc.cut_engine import prune_and_split_crg_core_sdc
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import CrgViewSnapshot, DFT_MODES, DIALECTS
from soc_sdc.verifier import verify_audit_self_check, verify_physical_stage, verify_static_sdc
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
        lines, crg_inst_id="top", crg_hp="", pruned_crgs=set(), view=CrgViewSnapshot(name="default"), clock_inputs=[]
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
                "pins": [{"crg_id": "a", "rel_pin": "u_a/c"}, {"crg_id": "b", "rel_pin": "u_b/c"}],
            },
            {
                "clock": "clk_macro_root",
                "owner_crg": "a",
                "period_ns": 5.0,
                "duty_cycle": 50.0,
                "target_kind": "macro_pin",
                "target": "u_pll_macro/clk_o",
                "pins": [{"crg_id": "a", "rel_pin": "u_a/m"}, {"crg_id": "b", "rel_pin": "u_b/m"}],
            },
            {
                "clock": "clk_bus_pin",
                "owner_crg": "a",
                "period_ns": 8.0,
                "duty_cycle": 40.0,
                "target_kind": "crg_pins",
                "pins": [{"crg_id": "a", "rel_pin": "u_a/clk[0]"}, {"crg_id": "b", "rel_pin": "u_b/clk[1]"}],
            },
        ],
    )
    # Prune consumer 'a' only -> port & macro_pin preserved verbatim; crg_pins cleanly re-emitted
    res = prune_and_split_crg_core_sdc(
        lines, crg_inst_id="top", crg_hp="", pruned_crgs={"a"}, view=view, clock_inputs=[]
    )
    txt = "\n".join(res.crg_body_lines)
    assert "create_clock -name clk_port_root -period 10.0 -waveform {0 5.0} [get_ports clk_port_root]" in txt
    assert 'create_clock -name clk_macro_root -period 5.0 -waveform {0 2.5} [get_pins "u_pll_macro/clk_o"]' in txt
    assert r'create_clock -name clk_bus_pin -period 8.0000 -waveform {0.0000 3.2000} [get_pins "u_b/clk\[1\]"]' in txt
    assert not res.pruned_shared_clks
    assert [r["clock"] for r in res.reemitted_shared_roots] == ["clk_bus_pin"]

    # Prune ALL consumers {'a', 'b'} -> port, macro_pin, and crg_pins all dropped & recorded in pruned_shared_clks
    res_all = prune_and_split_crg_core_sdc(
        lines, crg_inst_id="top", crg_hp="", pruned_crgs={"a", "b"}, view=view, clock_inputs=[]
    )
    assert not any("create_clock " in ln for ln in res_all.crg_body_lines)
    assert res_all.pruned_shared_clks == {"clk_port_root", "clk_macro_root", "clk_bus_pin"}


def test_verifier_enforces_dialect_sync_pin_filters(tmp_path: Path) -> None:
    """Verifier rejects swapped Synopsys/Cadence/Vivado get_pins -filter attributes."""
    syn_bad = tmp_path / "syn_bad.sdc"
    syn_bad.write_text('get_pins -quiet -filter "direction == in && is_clock == false" "u_sync/d"\n', encoding="utf-8")
    assert not verify_static_sdc(syn_bad, dialect="synopsys").ok
    assert verify_static_sdc(syn_bad, dialect="cadence").ok

    cad_bad = tmp_path / "cad_bad.sdc"
    cad_bad.write_text('get_pins -quiet -filter "pin_direction == in && is_clock_pin == false" "u_sync/d"\n', encoding="utf-8")
    assert not verify_static_sdc(cad_bad, dialect="cadence").ok
    assert verify_static_sdc(cad_bad, dialect="synopsys").ok

    viv_bad = tmp_path / "viv_bad.sdc"
    viv_bad.write_text('get_pins -quiet -filter "direction == in && is_clock == false" "u_sync/d"\n', encoding="utf-8")
    assert not verify_static_sdc(viv_bad, dialect="vivado").ok


def test_disjoint_mode_macro_clocks_hier_var_ext_dft_and_zero_values(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj, dft_emit_basic_clks=True)

    # Create HIER_VAR RAW_IP under u_npu_sub (should appear in all_rtl, be skipped in tapeout_mix!)
    hv_sdc = proj / "ip_sdc" / "npu_dma.sdc"
    hv_sdc.write_text('set_false_path -from [get_cells -quiet "${DMA_HIER}/cfg_a*"] -to [get_cells -quiet "$DMA_HIER/cfg_b*"]\n', encoding="utf-8")

    wb = openpyxl.load_workbook(spec_p)
    # Set strip_internal_anchors=FALSE? No, keep TRUE and test HIER_VAR + EXT_DFT_SDC + zero delays + disjoint mode clocks
    wb["2_Instances"].append(["npu_dma", "RAW_IP", "u_npu_sub/u_dma", "", "ip_sdc/npu_dma.sdc", "HIER_VAR", "DMA_HIER", "", ""])
    wb["2_Instances"].append(["ext_dft", "EXT_DFT_SDC", "", "", "stuckat_shift:ext_dft/tessent_shift.sdc;mbist:ext_dft/mbist.sdc", "", "", "", ""])
    # Disjoint mode periods for same clock name + 40% duty
    wb["3_Macro_Clocks"].append(["usb_phy_clk", "ddr_phy", "PIN", "usb_clk_o", 8.0, 40.0, "dom_usb", "LP", "ALL", ""])
    wb["3_Macro_Clocks"].append(["usb_phy_clk", "ddr_phy", "PIN", "usb_clk_o", 4.0, 40.0, "dom_usb", "TURBO", "ALL", ""])
    # Zero Max_Delay_ns and Min_Delay_ns preserved
    wb["5_IO_Timing"].append(["IF_ZERO", "GPIO0", "OUT", "ALL", "SYS_SYNC", "clk_axi_fab", "FALSE", 0.0, 0.0, "", "", "", "Zero budget"])
    wb.save(spec_p)

    out_dir = tmp_path / "out"
    res = build_project(parse_excel(spec_p), out_dir)
    assert not [i for i in res.lint_issues if i.severity == "ERROR"]
    assert any(i.code == "SOC-DFT-INFO" for i in res.lint_issues)

    # Disjoint mode periods & 40% duty
    lp_sdc = (out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_lp.sdc").read_text(encoding="utf-8")
    turbo_sdc = (out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc").read_text(encoding="utf-8")
    assert "create_clock -name usb_phy_clk -period 8.0000 -waveform {0.0000 3.2000}" in lp_sdc
    assert "create_clock -name usb_phy_clk -period 4.0000 -waveform {0.0000 1.6000}" in turbo_sdc
    # Zero budgets preserved
    assert "set_output_delay -clock [get_clocks clk_axi_fab] -max 0.0000" in turbo_sdc
    assert "set_output_delay -clock [get_clocks clk_axi_fab] -min 0.0000" in turbo_sdc
    # HIER_VAR expanded in all_rtl, skipped in tapeout_mix (since u_npu_sub=etm)
    assert '"u_npu_sub/u_dma/cfg_a*"' in turbo_sdc and '"u_npu_sub/u_dma/cfg_b*"' in turbo_sdc
    mix_sdc = (out_dir / "synopsys" / "cuts" / "tapeout_mix" / "modes" / "func_turbo.sdc").read_text(encoding="utf-8")
    assert "u_npu_sub/u_dma" not in mix_sdc

    # Manifest DFT load_order prioritizes EXT_DFT_SDC over basic_clks
    mf = yaml.safe_load(res.manifest_path.read_text(encoding="utf-8"))
    shift_entry = mf["cuts"]["all_rtl"]["dialects"]["synopsys"]["dft_modes"]["stuckat_shift"]
    assert shift_entry["dft_clock_files"] == ["ext_dft/tessent_shift.sdc"]
    cap_entry = mf["cuts"]["all_rtl"]["dialects"]["synopsys"]["dft_modes"]["stuckat_capture"]
    assert cap_entry["dft_clock_files"] == ["synopsys/cuts/all_rtl/dft/basic_clks_stuckat_capture.sdc"]

    # Verify all basic_clks_*.sdc across all 3 dialects in tclsh safe interp
    for d in DIALECTS:
        for dm in DFT_MODES:
            bp = out_dir / d / "cuts" / "all_rtl" / "dft" / f"basic_clks_{dm}.sdc"
            vr = verify_static_sdc(bp)
            assert vr.ok, f"{bp} failed tclsh verify: {vr.errors}"

    # Verify stage_pre_cts.tcl passes WITH clock list and fails WITHOUT clock list
    cl_p = out_dir / "synopsys" / "cuts" / "all_rtl" / "clock_lists" / "turbo_clocks.tcl"
    assert verify_physical_stage(res.physical_paths["pre_cts"], cl_p).ok
    assert not verify_static_sdc(res.physical_paths["pre_cts"]).ok
    assert not verify_static_sdc(res.physical_paths["post_cts"]).ok


def test_tempus_branch_and_subsys_all_dialects_in_tclsh(tmp_path: Path) -> None:
    # 1. SUBSYS 3-dialect tclsh verification
    sub_p = tmp_path / "sub.xlsx"
    write_template_excel(sub_p, scope="SUBSYS")
    wb = openpyxl.load_workbook(sub_p)
    wb["3_Macro_Clocks"].append(["clk_i", "", "PORT", "clk_i", 10.0, 50.0, "dom_sub", "ALL", "ALL", ""])
    wb["5_IO_Timing"].append(["BB_1", "IN", "ALL_OTHER", "clk_i", "FALSE", "60%", "0.0", "", "", "ALL", ""])
    wb["5_IO_Timing"].append(["BB_2", "OUT", "ALL_OTHER", "clk_i", "FALSE", "", "", "50%", "0.1", "ALL", ""])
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
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", encoding="utf-8", delete=True) as tf:
        tf.write(tempus_driver)
        tf.flush()
        proc = subprocess.run([tclsh, tf.name], text=True, capture_output=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    assert "TEMPUS_RE:-redundant" in proc.stdout
    assert "PASS:" in proc.stdout
