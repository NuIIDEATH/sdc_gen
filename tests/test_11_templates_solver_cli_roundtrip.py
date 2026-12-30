"""Group 11: All 9 templates x 3 dialects in tclsh, anchor error handling, 3-bucket solver, CLI & SUBSYS->TOP roundtrip."""

from __future__ import annotations

import re
from pathlib import Path

import openpyxl
import pytest
import yaml
from soc_sdc.cli import main as cli_main
from soc_sdc.compiler import build_project
from soc_sdc.cut_engine import prune_and_split_crg_core_sdc
from soc_sdc.domain_solver import solve_surviving_clock_relations
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import DIALECTS, ClockGroupRuleSpec, CrgViewSnapshot
from soc_sdc.verifier import verify_static_sdc

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_all_9_builtin_templates_three_dialects_zero_placeholders_and_tclsh(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)
    wb = openpyxl.load_workbook(spec_p)

    # All 5 built-in CDC templates
    ws6 = wb["6_CDC"]
    for idx, tpl in enumerate(
        (
            "std_async_fifo",
            "std_dmux_handshake",
            "arm_adb400",
            "axi_async_bridge",
            "example_custom_cdc",
        ),
        1,
    ):
        ws6.append(
            [
                f"CDC_TPL_{idx}",
                "BRIDGE",
                "ALL",
                "INTERFACE",
                "clk_axi_fab",
                "ddr_dfi_clk",
                tpl,
                f"u_br_{idx}",
                2,
                0.8,
                None,
                "qa",
                f"tpl {tpl}",
            ]
        )

    # All 4 built-in IO templates
    ws5 = wb["5_IO_Timing"]
    for idx, tpl in enumerate(
        ("rgmii_ddr", "spi_master", "i2c_od", "example_custom_io"), 1
    ):
        ws5.append(
            [
                f"IF_TPL_{idx}",
                "GPIO0",
                "INOUT",
                "ALL",
                "TEMPLATE",
                "clk_axi_fab",
                "TRUE",
                None,
                None,
                "",
                tpl,
                "clk_sig=SPI0_SCLK",
                f"io {tpl}",
            ]
        )
    wb.save(spec_p)

    out_dir = tmp_path / "out"
    res = build_project(parse_excel(spec_p), out_dir)
    assert not [i for i in res.lint_issues if i.severity == "ERROR"]

    for d in DIALECTS:
        sdc_p = out_dir / d / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
        text = sdc_p.read_text(encoding="utf-8")
        # Zero unexpanded ${UPPER_PLACEHOLDER} left behind
        leftovers = re.findall(r"\$\{[A-Z0-9_]+\}", text)
        assert not leftovers, (
            f"{sdc_p} has unexpanded template placeholders: {leftovers}"
        )
        vr = verify_static_sdc(sdc_p)
        assert vr.ok, f"{sdc_p} failed tclsh verify: {vr.errors}"


def test_malformed_crg_anchors_raise_and_keep_anchors_option(tmp_path: Path) -> None:
    view = CrgViewSnapshot(name="default")

    with pytest.raises(ValueError, match="Nested @crg_inst_begin"):
        prune_and_split_crg_core_sdc(
            ["# @crg_inst_begin a u_a", "# @crg_inst_begin b u_b"],
            crg_inst_id="top",
            crg_hp="",
            pruned_crgs=set(),
            view=view,
            clock_inputs=[],
        )

    with pytest.raises(ValueError, match="Unclosed @crg_inst_begin"):
        prune_and_split_crg_core_sdc(
            ["# @crg_inst_begin a u_a", "create_clock -name c -period 5 [get_ports c]"],
            crg_inst_id="top",
            crg_hp="",
            pruned_crgs=set(),
            view=view,
            clock_inputs=[],
        )

    with pytest.raises(ValueError, match="Unmatched @crg_ext_root_end"):
        prune_and_split_crg_core_sdc(
            ["# @crg_ext_root_end"],
            crg_inst_id="top",
            crg_hp="",
            pruned_crgs=set(),
            view=view,
            clock_inputs=[],
        )

    with pytest.raises(ValueError, match="Unclosed @crg_shared_root_begin"):
        prune_and_split_crg_core_sdc(
            ["# @crg_shared_root_begin osc_24m"],
            crg_inst_id="top",
            crg_hp="",
            pruned_crgs=set(),
            view=view,
            clock_inputs=[],
        )

    with pytest.raises(ValueError, match="Unclosed @crg_hw_req_cross_begin"):
        prune_and_split_crg_core_sdc(
            ["# @crg_hw_req_cross_begin top npu hw_req_x"],
            crg_inst_id="top",
            crg_hp="",
            pruned_crgs=set(),
            view=view,
            clock_inputs=[],
        )

    # strip_internal_anchors = FALSE keeps anchors without triggering SOC-L15
    proj = tmp_path / "keep_a"
    spec_p = build_v2_fixture_workspace(proj)
    wb = openpyxl.load_workbook(spec_p)
    ws1 = wb["1_Overview"]
    for r in range(2, ws1.max_row + 1):
        if ws1.cell(r, 1).value == "strip_internal_anchors":
            ws1.cell(r, 2, "FALSE")
    wb.save(spec_p)
    out_dir = tmp_path / "out_keep"
    res = build_project(parse_excel(spec_p), out_dir)
    assert not [i for i in res.lint_issues if i.code == "SOC-L15"]
    sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "# @crg_inst_begin top" in sdc


def test_solver_3bucket_transitive_merge_excl_pruning_and_same_domain_async() -> None:
    view = CrgViewSnapshot(
        name="default",
        clock_periods_ns={"c_a": 2.0, "c_b": 4.0, "c_c": 5.0, "c_d": 8.0, "c_e": 10.0},
        domains={
            "dom_a": ["c_a"],
            "dom_b": ["c_b"],
            "dom_c": ["c_c"],
            "dom_d": ["c_d", "c_e"],
        },
        exclusive_pairs=[
            {
                "name": "mux3",
                "relation": "physically_exclusive",
                "branches": [["c_a"], ["c_b"], ["c_d"]],
            },
            {
                "name": "mux2_dead",
                "relation": "logically_exclusive",
                "branches": [["c_b"], ["c_c"]],
            },
        ],
    )
    # Prune c_c -> mux2_dead drops (<2 branches); mux3 keeps 3 branches;
    # Transitive SYNC_MERGE: dom_b -> dom_a, and ASYNC split c_d vs c_e inside dom_d
    rules = [
        ClockGroupRuleSpec("R_MERGE", "SYNC_MERGE", "ALL", "dom_a", "dom_b"),
        ClockGroupRuleSpec("R_SPLIT", "ASYNC", "ALL", "c_d", "c_e"),
    ]
    solved = solve_surviving_clock_relations(
        scope_name="t",
        mode_name="NOM",
        view=view,
        pruned_clks={"c_c"},
        pruned_crgs=set(),
        macro_clocks=[],
        virtual_clocks_extra=[],
        derived_io_clocks=[],
        clock_group_rules=rules,
    )
    assert "c_c" not in solved.all_clocks
    # mux2_dead dropped because c_c pruned leaving only 1 branch
    assert [g[0] for g in solved.exclusive_groups] == ["mux3"]
    # c_a and c_b merged into dom_a
    assert solved.clock_to_domain["c_b"] == "dom_a"
    # c_d and c_e same domain but explicitly split async
    assert not solved.relations.is_same_clock_group("c_d", "c_e")
    # Every async_group has no exclusive pairs mixed in same group
    for _n, grps in solved.async_groups:
        for i in range(len(grps)):
            for j in range(i + 1, len(grps)):
                for x in grps[i]:
                    for y in grps[j]:
                        assert not solved.relations.is_exclusive_pair(x, y)


def test_real_subsys_to_chip_top_handoff_roundtrip_and_cli(tmp_path: Path) -> None:
    # Step 1: init-template & build a real SUBSYS project
    sub_dir = tmp_path / "sub_proj"
    sub_spec_p = sub_dir / "isp_sub_sdc.xlsx"
    assert cli_main(["init-template", "--scope", "subsys", "-o", str(sub_spec_p)]) == 0
    wb_s = openpyxl.load_workbook(sub_spec_p)
    for r in range(2, wb_s["1_Overview"].max_row + 1):
        if wb_s["1_Overview"].cell(r, 1).value == "chip_name":
            wb_s["1_Overview"].cell(r, 2, "isp_sub")
    wb_s["2_Instances"].append(
        ["isp_pll", "HARD_MACRO", "u_isp_pll", "", "", "", "", "", ""]
    )
    wb_s["3_Macro_Clocks"].append(
        [
            "clk_isp_pll",
            "isp_pll",
            "PIN",
            "clk_out",
            3.0,
            50.0,
            "dom_isp",
            "ALL",
            "ALL",
            "",
        ]
    )
    wb_s["7_Exceptions"].append(
        [
            "EX_ISP_INT",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_isp_core/cfg*",
            "",
            "",
            "",
            "qa",
            "internal",
        ]
    )
    wb_s["7_Exceptions"].append(
        [
            "EX_ISP_IF",
            "FP",
            "ALL",
            "ALL",
            "INTERFACE",
            "cell:u_isp_if/sync*",
            "",
            "",
            "",
            "qa",
            "interface",
        ]
    )
    wb_s.save(sub_spec_p)

    sub_out = tmp_path / "sub_out"
    assert cli_main(["build", str(sub_spec_p), "-o", str(sub_out), "--strict"]) == 0
    handoff_p = sub_out / "isp_sub_handoff.yaml"
    assert handoff_p.is_file()

    # Step 2: Mount generated isp_sub_handoff.yaml into a CHIP_TOP project
    top_dir = tmp_path / "top_proj"
    top_spec_p = build_v2_fixture_workspace(top_dir)
    wb_t = openpyxl.load_workbook(top_spec_p)
    wb_t["2_Instances"].append(
        [
            "isp_sub",
            "SUBSYS",
            "u_isp_sub",
            "",
            str(handoff_p),
            "MANIFEST",
            "",
            "rtl",
            "",
        ]
    )
    wb_t.save(top_spec_p)

    top_out = tmp_path / "top_out"
    assert (
        cli_main(
            [
                "build",
                str(top_spec_p),
                "-o",
                str(top_out),
                "--strict",
                "--cut-name",
                "isp_ilm",
                "--cut",
                "u_isp_sub=ilm",
            ]
        )
        == 0
    )

    rtl_sdc = (
        top_out / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    ilm_sdc = (
        top_out / "synopsys" / "cuts" / "isp_ilm" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    etm_sdc = (
        top_out / "synopsys" / "cuts" / "all_etm" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")

    # all_rtl: macro clock at u_isp_sub/u_isp_pll/clk_out + BOTH internal & interface exceptions
    assert (
        'create_clock -name clk_isp_pll -period 3.0000 -waveform {0.0000 1.5000} [get_pins "u_isp_sub/u_isp_pll/clk_out"]'
        in rtl_sdc
    )
    assert '"u_isp_sub/u_isp_core/cfg*"' in rtl_sdc
    assert '"u_isp_sub/u_isp_if/sync*"' in rtl_sdc

    # isp_ilm: keeps INTERFACE, drops INTERNAL
    assert '"u_isp_sub/u_isp_if/sync*"' in ilm_sdc
    assert '"u_isp_sub/u_isp_core/cfg*"' not in ilm_sdc

    # all_etm: drops internal macro clock & both exceptions
    assert "clk_isp_pll" not in etm_sdc
    assert "EX_ISP_INT" not in etm_sdc
    assert "EX_ISP_IF" not in etm_sdc

    # CLI lint & import-raw-sdc & invalid --cut check
    assert cli_main(["lint", str(top_spec_p), "--strict"]) == 0
    raw_in = tmp_path / "v.sdc"
    raw_in.write_text("set_false_path -from [get_pins a/b[0]]\n", encoding="utf-8")
    raw_out = tmp_path / "v_out.sdc"
    assert (
        cli_main(["import-raw-sdc", str(raw_in), "--hier", "u_x", "-o", str(raw_out)])
        == 0
    )
    assert r'"u_x/a/b\[0\]"' in raw_out.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid --cut"):
        cli_main(["lint", str(top_spec_p), "--cut", "missing_equals"])


def test_mounted_single_crg_hier_and_blk_hier_prefix(tmp_path: Path) -> None:
    """Verify non-empty CRG Hier_Path resolves both ${_crg_hp} and parent ${_crg_blk_hp}."""
    crg_dir = tmp_path / "single_crg"
    for d in DIALECTS:
        (crg_dir / d / "modes").mkdir(parents=True, exist_ok=True)
        (crg_dir / d / "dft_modes").mkdir(parents=True, exist_ok=True)
        (crg_dir / d / "modes" / "sub_default_core.sdc").write_text(
            "# @crg_preamble_begin\nset _crg_hp {}\nset _crg_blk_hp {}\n# @crg_preamble_end\n"
            "# @crg_inst_begin my_crg .\n"
            'create_clock -name pll_sub -period 4.0 [get_pins "${_crg_blk_hp}u_pll/clk_out"]\n'
            'create_generated_clock -name clk_div2 -source [get_pins "${_crg_blk_hp}u_pll/clk_out"] -master_clock [get_clocks pll_sub] -divide_by 2 -add [get_pins "${_crg_hp}u_clk_tree/u_div2/clk_out"]\n'
            "# @crg_inst_end my_crg\n"
            "# @crg_epilogue\nunset -nocomplain _crg_hp _crg_blk_hp\n",
            encoding="utf-8",
        )
        for dm in (
            "stuckat_shift",
            "stuckat_capture",
            "atspeed_shift",
            "atspeed_capture",
            "mbist",
        ):
            (crg_dir / d / "dft_modes" / f"sub_dft_{dm}.sdc").write_text(
                "# @crg_preamble_begin\nset _crg_hp {}\nset _crg_blk_hp {}\n# @crg_preamble_end\n"
                "# @crg_inst_begin my_crg .\n"
                'set_case_analysis 1 [get_pins "${_crg_hp}dft_scan_mode"]\n'
                "# @crg_inst_end my_crg\n"
                "# @crg_epilogue\nunset -nocomplain _crg_hp _crg_blk_hp\n",
                encoding="utf-8",
            )
    mf = {
        "schema_version": "1.2",
        "module": "sub_crg",
        "hier_scope": "crg_inst",
        "artifacts": {
            "sdc": {
                "subst_vars": {
                    "hier_prefix": "_crg_hp",
                    "blk_hier_prefix": "_crg_blk_hp",
                },
                "dialects": {
                    d: {
                        "modes": {
                            "default": {"core": f"{d}/modes/sub_default_core.sdc"}
                        },
                        "dft_modes": {
                            dm: f"{d}/dft_modes/sub_dft_{dm}.sdc"
                            for dm in (
                                "stuckat_shift",
                                "stuckat_capture",
                                "atspeed_shift",
                                "atspeed_capture",
                                "mbist",
                            )
                        },
                    }
                    for d in DIALECTS
                },
            }
        },
        "crg_instances": {
            "my_crg": {
                "rel_hier": "",
                "all_clocks": ["pll_sub", "clk_div2"],
                "drives_clocks": [],
            }
        },
        "default_view": {
            "clock_periods_ns": {"pll_sub": 4.0, "clk_div2": 8.0},
            "clock_sources": {
                "pll_sub": {
                    "scope": "block_pin",
                    "targets": [
                        {"kind": "pin", "path": "u_pll/clk_out", "crg_id": "my_crg"}
                    ],
                }
            },
            "domains": {"dom_sub": ["pll_sub", "clk_div2"]},
            "inst_clocks": {"my_crg": ["pll_sub", "clk_div2"]},
            "external_boundary_clocks": [],
            "shared_root_clocks": [],
        },
        "modes": [],
    }
    (crg_dir / "sub_crg_sdc_manifest.yaml").write_text(
        yaml.safe_dump(mf, sort_keys=False), encoding="utf-8"
    )

    spec_p = tmp_path / "sub_mounted.xlsx"
    write_template_excel(spec_p, scope="SUBSYS")
    wb = openpyxl.load_workbook(spec_p)
    wb["2_Instances"].append(
        [
            "my_crg",
            "CRG",
            "u_sub/u_my_crg",
            "",
            "single_crg/sub_crg_sdc_manifest.yaml",
            "MANIFEST",
            "",
            "",
            "",
        ]
    )
    wb.save(spec_p)

    out_dir = tmp_path / "out_mounted"
    res = build_project(parse_excel(spec_p), out_dir)
    assert not [i for i in res.lint_issues if i.severity == "ERROR"]
    sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_default.sdc"
    ).read_text(encoding="utf-8")
    assert '[get_pins "u_sub/u_pll/clk_out"]' in sdc
    assert '[get_pins "u_sub/u_my_crg/u_clk_tree/u_div2/clk_out"]' in sdc
    dft = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "dft" / "case_stuckat_shift.sdc"
    ).read_text(encoding="utf-8")
    assert '[get_pins "u_sub/u_my_crg/dft_scan_mode"]' in dft
