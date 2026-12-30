"""Group 9: Adversarial edge-case & stress tests across upstream, cut engine, compiler, and linter."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest
import yaml
from soc_sdc.compiler import build_project
from soc_sdc.cut_engine import (
    build_hierarchy_tree,
    collect_active_cut_scope,
)
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import CutProfile, SubsysHandoff
from soc_sdc.upstream import (
    dump_subsys_handoff,
    expand_pinmux_sdc,
    load_and_strip_crg_sdc,
    load_crg_manifest,
    load_pinmux_manifest,
    resolve_pinmux_signal,
)

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_crg_conservation_and_residual_var_errors(tmp_path: Path) -> None:
    # 1. Broken clock set conservation must raise ValueError
    bad_mf = tmp_path / "bad_crg_manifest.yaml"
    bad_mf.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.2",
                "module": "bad_soc",
                "hier_scope": "stitched_container",
                "artifacts": {"sdc": {"dialects": {}}},
                "crg_instances": {"top": {"rel_hier": "u_top"}},
                "default_view": {
                    "domains": {"d1": ["clk_a", "clk_b"]},
                    "inst_clocks": {"top": ["clk_a"]},  # missing clk_b!
                    "external_boundary_clocks": [],
                    "shared_root_clocks": [],
                },
                "modes": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="conservation failed"):
        load_crg_manifest(bad_mf)

    # 2. Residual ${_crg_*} raises ValueError
    bad_crg_sdc = tmp_path / "bad_crg.sdc"
    bad_crg_sdc.write_text(
        'create_clock -name c [get_pins "${_crg_unknown}x"]\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="residual"):
        load_and_strip_crg_sdc(
            bad_crg_sdc,
            "u_top/",
            "",
            {"hier_prefix": "_crg_hp", "blk_hier_prefix": "_crg_blk_hp"},
        )

    # 3. Residual ${_pmx_*} raises ValueError
    bad_pmx_sdc = tmp_path / "bad_pmx.sdc"
    bad_pmx_sdc.write_text(
        'set_case_analysis 0 [get_pins "${_pmx_oops}x"]\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="residual"):
        expand_pinmux_sdc(bad_pmx_sdc, "u_pmx", "u_padring")


def test_pinmux_in_mux_blocked_broadcast_direct_and_func_base(tmp_path: Path) -> None:
    pmx_mf_p = tmp_path / "pinmux_manifest.yaml"
    pmx_mf_p.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.3",
                "padring": {"inst_name": "u_padring"},
                "artifacts": {"sdc": {}},
                "signal_to_pads": {"SIG_BASE": ["PAD_BASE"]},
                "scenario_selections": {
                    "sc1": {
                        "pads": {
                            "PAD_DIRECT": {"signal": "OTHER", "dir": "IO"},
                            "PAD_OUT1": {"signal": "BCAST_O", "dir": "O"},
                            "PAD_OUT2": {"signal": "BCAST_O", "dir": "O"},
                            "PAD_IN_A": {"signal": "RX_IN", "dir": "I"},
                            "PAD_IN_WRONG": {"signal": "DIFFERENT_SIG", "dir": "I"},
                        },
                        "in_muxes": {
                            "RX_IN": "PAD_IN_WRONG",  # blocked: pad assigned to DIFFERENT_SIG
                            "RX_DEAD": "PAD_NONEXISTENT",
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    mf = load_pinmux_manifest(pmx_mf_p)

    # Direct physical pad
    pads, tag, err = resolve_pinmux_signal(mf, "sc1", "PAD_DIRECT")
    assert pads == ["PAD_DIRECT"] and tag == "DIRECT_PAD" and err is None

    # Output broadcast (1-to-many)
    pads, tag, err = resolve_pinmux_signal(mf, "sc1", "BCAST_O")
    assert (
        pads == ["PAD_OUT1", "PAD_OUT2"] and tag == "MAPPED_BROADCAST" and err is None
    )

    # Blocked by in_muxes (assigned to different signal)
    pads, tag, err = resolve_pinmux_signal(mf, "sc1", "RX_IN")
    assert pads == [] and tag == "BLOCKED_BY_IN_MUX" and err is not None

    # Blocked by in_muxes (pad not active at all)
    pads, tag, err = resolve_pinmux_signal(mf, "sc1", "RX_DEAD")
    assert pads == [] and tag == "BLOCKED_BY_IN_MUX" and err is not None

    # FUNC_BASE fallback via signal_to_pads
    pads, tag, err = resolve_pinmux_signal(mf, "FUNC_BASE", "SIG_BASE")
    assert pads == ["PAD_BASE"] and tag == "MAPPED" and err is None


def test_deep_3level_hierarchy_default_cut_and_cycle_safety(tmp_path: Path) -> None:
    # 1. 3-level nested handoffs: cpu_sub -> cluster0 -> core0 (default_cut=etm), core1 (default_cut=ilm)
    ho_dir = tmp_path / "ho"
    ho_dir.mkdir()
    dump_subsys_handoff(
        SubsysHandoff(
            subsys_name="core0",
            exceptions=[
                {
                    "ex_id": "EX_C0_INT",
                    "type": "FP",
                    "view_scope": "INTERNAL",
                    "from_obj": "cell:u_c0/r*",
                    "owner": "a",
                    "reason": "r",
                }
            ],
        ),
        ho_dir / "core0.yaml",
    )
    dump_subsys_handoff(
        SubsysHandoff(
            subsys_name="core1",
            exceptions=[
                {
                    "ex_id": "EX_C1_INT",
                    "type": "FP",
                    "view_scope": "INTERNAL",
                    "from_obj": "cell:u_c1/r*",
                    "owner": "a",
                    "reason": "r",
                },
                {
                    "ex_id": "EX_C1_IF",
                    "type": "FP",
                    "view_scope": "INTERFACE",
                    "from_obj": "cell:u_c1/if*",
                    "owner": "a",
                    "reason": "r",
                },
            ],
        ),
        ho_dir / "core1.yaml",
    )
    dump_subsys_handoff(
        SubsysHandoff(
            subsys_name="cluster0",
            child_subsystems=[
                {
                    "inst_id": "core0",
                    "rel_hier": "u_core0",
                    "handoff_file": "core0.yaml",
                    "default_cut": "etm",
                },
                {
                    "inst_id": "core1",
                    "rel_hier": "u_core1",
                    "handoff_file": "core1.yaml",
                    "default_cut": "ilm",
                },
            ],
        ),
        ho_dir / "cluster0.yaml",
    )
    dump_subsys_handoff(
        SubsysHandoff(
            subsys_name="cpu_sub",
            child_subsystems=[
                {
                    "inst_id": "cluster0",
                    "rel_hier": "u_cluster0",
                    "handoff_file": "cluster0.yaml",
                    "default_cut": "rtl",
                },
            ],
        ),
        ho_dir / "cpu_sub.yaml",
    )

    spec_p = tmp_path / "deep.xlsx"
    write_template_excel(spec_p, scope="CHIP_TOP")
    wb = openpyxl.load_workbook(spec_p)
    wb["2_Instances"].append(
        [
            "cpu_sub",
            "SUBSYS",
            "u_cpu_sub",
            "",
            "ho/cpu_sub.yaml",
            "MANIFEST",
            "",
            "rtl",
            "",
        ]
    )
    wb.save(spec_p)
    spec = parse_excel(spec_p)
    roots, issues = build_hierarchy_tree(spec)
    assert not issues

    # Built-in all_rtl MUST ignore core0 default_cut=etm and include EX_C0_INT & EX_C1_INT
    sc_rtl = collect_active_cut_scope(
        spec, roots, CutProfile(name="all_rtl", default_view="rtl", force_default=True)
    )
    ex_rtl = {e.ex_id for e in sc_rtl.exceptions}
    assert {"EX_C0_INT", "EX_C1_INT", "EX_C1_IF"} <= ex_rtl

    # Custom cut honors default_cut: core0=etm (dropped), core1=ilm (only EX_C1_IF kept)
    sc_custom = collect_active_cut_scope(
        spec, roots, CutProfile(name="custom", default_view="rtl", force_default=False)
    )
    ex_custom = {e.ex_id for e in sc_custom.exceptions}
    assert "EX_C0_INT" not in ex_custom
    assert "EX_C1_INT" not in ex_custom
    assert "EX_C1_IF" in ex_custom
    assert "u_cpu_sub/u_cluster0/u_core0" in sc_custom.etm_partitions

    # 2. Cycle in 2_Instances (root -> a -> b -> a) triggers SOC-L08 and NEVER causes RecursionError
    cyc_p = tmp_path / "cycle.xlsx"
    write_template_excel(cyc_p, scope="CHIP_TOP")
    wbc = openpyxl.load_workbook(cyc_p)
    wbc["2_Instances"].append(
        ["root_s", "SUBSYS", "u_root", "", "", "MANIFEST", "", "rtl", ""]
    )
    wbc["2_Instances"].append(
        ["sub_a", "SUBSYS", "u_root/u_a", "root_s", "", "MANIFEST", "", "rtl", ""]
    )
    wbc["2_Instances"].append(
        ["sub_b", "SUBSYS", "u_root/u_a/u_b", "sub_a", "", "MANIFEST", "", "rtl", ""]
    )
    # Handoff self-cycle
    ho_a = tmp_path / "ho_a.yaml"
    ho_b = tmp_path / "ho_b.yaml"
    dump_subsys_handoff(
        SubsysHandoff(
            subsys_name="a",
            child_subsystems=[
                {"inst_id": "b", "rel_hier": "u_b", "handoff_file": "ho_b.yaml"}
            ],
        ),
        ho_a,
    )
    dump_subsys_handoff(
        SubsysHandoff(
            subsys_name="b",
            child_subsystems=[
                {"inst_id": "a", "rel_hier": "u_a", "handoff_file": "ho_a.yaml"}
            ],
        ),
        ho_b,
    )
    wbc["2_Instances"].append(
        ["cyc_ho", "SUBSYS", "u_cyc", "", "ho_a.yaml", "MANIFEST", "", "rtl", ""]
    )
    wbc.save(cyc_p)

    spec_c = parse_excel(cyc_p)
    roots_c, issues_c = build_hierarchy_tree(spec_c)
    assert any(i.code == "SOC-L08" and "Cycle" in i.message for i in issues_c)
    # Manually inject cycle into node.children to verify collect_active_cut_scope guard
    roots_c[0].children[0].children[0].children.append(roots_c[0].children[0])
    sc_safe = collect_active_cut_scope(
        spec_c,
        roots_c,
        CutProfile(name="all_rtl", default_view="rtl", force_default=True),
    )
    assert "u_root" in sc_safe.partition_views


def test_clken_and_ext_hw_req_corner_cases(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)

    # Patch CRG manifest:
    # - LP mode: clken ratio=1 (skip), hw_req_ext_phy_vec bit_index=0 (falsy zero!)
    # - Add a scalar resolved_in_crg=false hw_req with NO 4_Links fallback -> SOC-L06 WARN/ERROR
    # - Add a gated-off capture hw_req & an unknown-launch-clock EXT_HW_REQ
    crg_mf_p = proj / "crg_out" / "soc_full_sdc_manifest.yaml"
    mf = yaml.safe_load(crg_mf_p.read_text(encoding="utf-8"))
    for item in mf["hw_req_inputs"]:
        if item["port"] == "hw_req_ext_phy_vec":
            item["bit_index"] = 0
            item["data_pin_suffixes"] = ["/d_async[0]"]
    mf["hw_req_inputs"].extend(
        [
            {
                "port": "hw_req_scalar_unbound",
                "crg_id": "top",
                "dst_clk": "clk_axi_fab",
                "dst_domains": ["dom_pll_sys"],
                "resolved_in_crg": False,
                "is_vector": False,
                "data_pin_suffixes": ["/d_async"],
                "sync_inst_variants": ["u_top_crg/u_sync_sc"],
            },
            {
                "port": "hw_req_scalar_bound",
                "crg_id": "top",
                "dst_clk": "clk_axi_fab",
                "dst_domains": ["dom_pll_sys"],
                "resolved_in_crg": False,
                "is_vector": False,
                "data_pin_suffixes": ["/d_async"],
                "sync_inst_variants": ["u_top_crg/u_sync_sc2"],
            },
            {
                "port": "hw_req_bad_launch",
                "crg_id": "top",
                "dst_clk": "clk_axi_fab",
                "dst_domains": ["dom_pll_sys"],
                "resolved_in_crg": False,
                "is_vector": False,
                "data_pin_suffixes": ["/d_async"],
                "sync_inst_variants": ["u_top_crg/u_sync_bad"],
            },
        ]
    )
    for m in mf["modes"]:
        m["hw_req_dst_clocks"]["hw_req_scalar_unbound"] = ["clk_axi_fab"]
        m["hw_req_dst_clocks"]["hw_req_scalar_bound"] = (
            [] if m["name"] == "LP" else ["clk_axi_fab"]
        )
        m["hw_req_dst_clocks"]["hw_req_bad_launch"] = ["clk_axi_fab"]
        if m["name"] == "LP":
            m["clken_ratios"]["cpu_cluster0__aclken_cpu_dbg"] = (
                1  # ratio=1 -> must skip!
            )
    mf["default_view"]["hw_req_dst_clocks"]["hw_req_scalar_unbound"] = ["clk_axi_fab"]
    mf["default_view"]["hw_req_dst_clocks"]["hw_req_scalar_bound"] = ["clk_axi_fab"]
    mf["default_view"]["hw_req_dst_clocks"]["hw_req_bad_launch"] = ["clk_axi_fab"]
    crg_mf_p.write_text(yaml.safe_dump(mf, sort_keys=False), encoding="utf-8")

    wb = openpyxl.load_workbook(spec_p)
    wb["4_Links"].append(
        [
            "LNK_MULTI_CLKEN",
            "CLKEN",
            "ALL",
            "INTERNAL",
            "top_crg_wrap",
            "cpu_cluster0__aclken_cpu_dbg",
            "u_a/*; u_b/*",
            "dave",
            "Multi pattern CLKEN",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_SCALAR_BOUND",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_req_scalar_bound",
            "ddr_dfi_clk",
            "dave",
            "Scalar EXT_HW_REQ",
        ]
    )
    wb["4_Links"].append(
        [
            "LNK_BAD_LAUNCH",
            "EXT_HW_REQ",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "hw_req_bad_launch",
            "nonexistent_clk",
            "dave",
            "Typo launch clk",
        ]
    )
    wb.save(spec_p)

    res = build_project(parse_excel(spec_p), tmp_path / "out", strict=True)
    # strict=True escalates SOC-L06 WARN (unbound + unknown launch clk) to ERROR
    l06_msgs = [
        i.message
        for i in res.lint_issues
        if i.code == "SOC-L06" and i.severity == "ERROR"
    ]
    assert any("hw_req_scalar_unbound" in m for m in l06_msgs)
    assert any("nonexistent_clk" in m for m in l06_msgs)

    lp_sdc = (
        tmp_path / "out" / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_lp.sdc"
    ).read_text(encoding="utf-8")
    turbo_sdc = (
        tmp_path / "out" / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")

    # bit_index=0 (falsy zero!) must expand exact gen_sync_bit\[0\]
    assert r"gen_sync_bit\[0\]/sync_ff0_q_reg*" in turbo_sdc
    # Scalar 6-variant expansion in TURBO, capture gated OFF in LP
    assert "u_sync_sc2/sync_ff0_q_reg*" in turbo_sdc
    assert "u_sync_sc2/u_sync_cell" in turbo_sdc
    assert "Skipped EXT_HW_REQ 'hw_req_scalar_bound' (capture clock gated OFF" in lp_sdc
    # CLKEN ratio=1 skipped in LP, multi-pattern full_name filter emitted in TURBO (Tempus-safe)
    assert "Skipped CLKEN 'cpu_cluster0__aclken_cpu_dbg'" in lp_sdc
    assert (
        "(full_name =~ u_a/* || full_name =~ u_b/*) && is_sequential == true"
        in turbo_sdc
    )


def test_exceptions_formats_soc_l05_precision_and_handoff_lint(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)

    # External exception file with backslash continuation, ${hier}, and a sneaky current_instance check in another test
    ext_ex = proj / "exceptions" / "multi.sdc"
    ext_ex.parent.mkdir(parents=True, exist_ok=True)
    ext_ex.write_text(
        "# @id EX_CONT_01\n"
        "# @mode TURBO\n"
        "# @stage PRE_CTS\n"
        "# @view INTERNAL\n"
        "# @owner grace\n"
        "# @reason Backslash continued exception\n"
        "set_false_path \\\n"
        '  -from [get_cells -quiet "${_hier}u_multi/src_reg*"] \\\n'
        '  -to [get_cells -quiet "${_hier}u_multi/dst_reg*"]\n',
        encoding="utf-8",
    )

    wb = openpyxl.load_workbook(spec_p)
    ws7 = wb["7_Exceptions"]
    # MCP 4:2, MCP 3 (hold=2), MCP 1:0 (hold=0!), CASE 1, FP -hold overlapping CDC (must NOT trigger SOC-L05!),
    # FP segment boundary u_ddr_ctrl/u_afifo_other/* (must NOT trigger SOC-L05!),
    # FP disjoint mode (LP vs TURBO CDC) (must NOT trigger SOC-L05!),
    # Unprefixed surviving clock + _reg* + pin + native [...]
    ws7.append(
        [
            "EX_MCP_42",
            "MCP",
            "ALL",
            "PRE_CTS",
            "INTERNAL",
            "pll_sys",
            "",
            "u_blk/dst_reg*",
            "4:2",
            "grace",
            "MCP 4:2",
        ]
    )
    ws7.append(
        [
            "EX_MCP_10",
            "MCP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_blk/a_reg*",
            "",
            "u_blk/u_sub/pin_d",
            "1:0",
            "grace",
            "MCP hold 0",
        ]
    )
    ws7.append(
        [
            "EX_CASE_1",
            "CASE",
            "ALL",
            "ALL",
            "INTERNAL",
            "",
            "",
            "pin:u_blk/mode_sel",
            "1",
            "grace",
            "Case 1",
        ]
    )
    ws7.append(
        [
            "EX_FP_HOLD_OK",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_ddr_ctrl/u_afifo/*",
            "",
            "",
            "-hold",
            "grace",
            "Hold FP allowed",
        ]
    )
    ws7.append(
        [
            "EX_FP_SEG_OK",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_ddr_ctrl/u_afifo_other/*",
            "",
            "",
            "",
            "grace",
            "Adjacent segment",
        ]
    )
    ws7.append(
        [
            "EX_FP_DISJ_MODE",
            "FP",
            "LP",
            "ALL",
            "INTERNAL",
            "cell:u_turbo_only_cdc/*",
            "",
            "",
            "",
            "grace",
            "LP only FP",
        ]
    )
    ws7.append(
        [
            "EX_NATIVE_BR",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            '[get_pins -quiet "${_hier}u_nat/p*"]',
            "",
            "",
            "",
            "grace",
            "Native Tcl",
        ]
    )
    ws7.append(
        [
            "EX_FILE_CONT",
            "FILE",
            "ALL",
            "ALL",
            "INTERNAL",
            "",
            "",
            "",
            "exceptions/multi.sdc",
            "grace",
            "File",
        ]
    )

    wb["6_CDC"].append(
        [
            "CDC_TURBO_ONLY",
            "INST",
            "TURBO",
            "INTERNAL",
            "clk_axi_fab",
            "ddr_dfi_clk",
            "GRAY_PTR",
            "u_turbo_only_cdc/*",
            2,
            0.8,
            None,
            "grace",
            "TURBO only CDC",
        ]
    )
    wb.save(spec_p)

    out_dir = tmp_path / "out"
    res = build_project(parse_excel(spec_p), out_dir)
    l05 = [i for i in res.lint_issues if i.code == "SOC-L05"]
    assert not l05, (
        f"Unexpected SOC-L05 false positives: {[i.format_line() for i in l05]}"
    )

    turbo_sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert '[get_cells -quiet "u_blk/dst_reg*"]' in turbo_sdc
    assert (
        "set_multicycle_path 4 -setup -from [get_clocks pll_sys] -to $_ex_to_"
        in turbo_sdc
    )
    assert (
        "set_multicycle_path 2 -hold -from [get_clocks pll_sys] -to $_ex_to_"
        in turbo_sdc
    )
    assert "@stage_scope PRE_CTS" in turbo_sdc
    assert (
        "set_multicycle_path 1 -setup" in turbo_sdc
        and "set_multicycle_path 0 -hold" in turbo_sdc
    )
    assert '[get_pins -quiet "u_blk/mode_sel"]' in turbo_sdc
    assert "set_case_analysis 1 $_ex_to_" in turbo_sdc
    assert '[get_cells -quiet "u_multi/src_reg*"]' in turbo_sdc
    assert '[get_cells -quiet "u_multi/dst_reg*"]' in turbo_sdc
    assert "set_false_path -from $_ex_raw_" in turbo_sdc
    # Verify NO double '**' on u_turbo_only_cdc/*
    assert "u_turbo_only_cdc/**" not in turbo_sdc

    # Now test handoff SOC-L05, SOC-L07, SOC-L14, and SOC-L15 via handoff + RAW_IP
    proj2 = tmp_path / "proj_ho_lint"
    spec_p2 = build_v2_fixture_workspace(proj2)
    bad_raw = proj2 / "handoffs" / "sub_bad_raw.sdc"
    bad_raw.write_text(
        "# FIXME_REVIEW [get_ports]\nproc evil_proc {} {}\n", encoding="utf-8"
    )
    ho_core0 = proj2 / "handoffs" / "core0_handoff.yaml"
    ho_data = yaml.safe_load(ho_core0.read_text(encoding="utf-8"))
    ho_data["instances"]["raw_ips"] = [
        {
            "inst_id": "sub_raw",
            "rel_hier": "u_sub_raw",
            "integration_mode": "DIRECT",
            "sdc_file": "sub_bad_raw.sdc",
        }
    ]
    ho_data["exceptions"].append(
        {
            "ex_id": "EX_HO_L05_L07",
            "type": "FP",
            "mode_scope": "ALL",
            "stage_scope": "ALL",
            "view_scope": "INTERNAL",
            "from_obj": "cell:u_core0_dbg/*",
            "owner": "",
            "reason": "",
        }
    )
    ho_core0.write_text(yaml.safe_dump(ho_data, sort_keys=False), encoding="utf-8")

    res2 = build_project(parse_excel(spec_p2), tmp_path / "out2", strict=True)
    codes2 = {i.code for i in res2.lint_issues if i.severity == "ERROR"}
    assert "SOC-L05" in codes2, (
        "Expected SOC-L05 on handoff FP overlapping handoff CLKEN"
    )
    assert "SOC-L07" in codes2, (
        "Expected SOC-L07 escalated to ERROR for handoff missing Owner/Reason"
    )
    assert "SOC-L14" in codes2, "Expected SOC-L14 on handoff RAW_IP # FIXME_REVIEW"
    assert "SOC-L15" in codes2, "Expected SOC-L15 on proc emitted via RAW_IP"
