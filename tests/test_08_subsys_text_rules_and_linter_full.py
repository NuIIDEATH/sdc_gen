"""Group 8: SUBSYS handoff, Git text rules, 8_Clock_Groups, ILM cut, IO TEMPLATE, and SOC-L* rules."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import yaml
from soc_sdc.cli import main as cli_main
from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import DIALECTS

from tests.fixtures_v2 import build_v2_fixture_workspace


def test_subsys_build_boundary_budgets_and_self_only_handoff(tmp_path: Path) -> None:
    proj = tmp_path / "subsys"
    proj.mkdir(parents=True, exist_ok=True)
    spec_p = proj / "demo_sub_sdc.xlsx"
    write_template_excel(spec_p, scope="SUBSYS")

    wb = openpyxl.load_workbook(spec_p)
    ws1 = wb["1_Overview"]
    for r in range(2, ws1.max_row + 1):
        k = ws1.cell(r, 1).value
        if k == "chip_name":
            ws1.cell(r, 2, "demo_sub")
        elif k == "top_module":
            ws1.cell(r, 2, "demo_sub_top")

    # Add a virtual clock in 5_IO_Timing + % math + explicit 0.0 Input_Min + ALL_OTHER
    ws5 = wb["5_IO_Timing"]
    rows5 = [
        [
            "BB_IN_EX",
            "IN",
            "req_valid,req_data",
            "vclk_sub",
            "TRUE",
            "60%",
            "0.0",
            "",
            "",
            "ALL",
            "Explicit input",
        ],
        [
            "BB_OTHER",
            "IN",
            "ALL_OTHER",
            "vclk_sub",
            "TRUE",
            "50%",
            "0.1",
            "",
            "",
            "ALL",
            "All other inputs",
        ],
    ]
    for r_idx, row in enumerate(rows5, 2):
        for c_idx, val in enumerate(row, 1):
            ws5.cell(r_idx, c_idx, val)

    # Add an exception & 8_Clock_Groups (must NOT leak into handoff.yaml)
    ws7 = wb["7_Exceptions"]
    ws7.cell(2, 1, "EX_SUB_01")
    ws7.cell(2, 2, "FP")
    ws7.cell(2, 3, "ALL")
    ws7.cell(2, 4, "ALL")
    ws7.cell(2, 5, "INTERNAL")
    ws7.cell(2, 6, "cell:u_sub_cfg/mode_reg*")
    ws7.cell(2, 10, "alice")
    ws7.cell(2, 11, "Static mode")

    ws8 = wb["8_Clock_Groups"]
    ws8.cell(2, 1, "CG_SUB_01")
    ws8.cell(2, 2, "ASYNC")
    ws8.cell(2, 3, "ALL")
    ws8.cell(2, 4, "vclk_sub")
    ws8.cell(2, 5, "vclk_sub")

    wb.save(spec_p)

    spec = parse_excel(spec_p)
    assert spec.boundary_budgets[0].input_min == "0.0"

    out_dir = tmp_path / "out_sub"
    res = build_project(spec, out_dir)
    assert res.handoff_path is not None and res.handoff_path.is_file()

    ho = yaml.safe_load(res.handoff_path.read_text(encoding="utf-8"))
    assert ho["schema_version"] == "2.0"
    assert ho["subsys_name"] == "demo_sub"
    assert "boundary_budgets" not in ho
    assert "clock_groups" not in ho
    assert len(ho["exceptions"]) == 1

    for d in DIALECTS:
        sdc = (
            out_dir / d / "cuts" / "all_rtl" / "modes" / "func_default.sdc"
        ).read_text(encoding="utf-8")
        assert "create_clock -name vclk_sub -period 10.0000" in sdc
        assert "-max 6.0000" in sdc  # 60% of 10.0ns
        assert "-min 0.0000" in sdc  # 0.0 preserved
        if d == "vivado":
            assert "[filter [all_inputs]" in sdc
        else:
            assert "[remove_from_collection [all_inputs]" in sdc


def test_text_rules_clock_groups_and_io_template(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)

    # Create external cdc_rules.yaml & exceptions/ext.sdc
    cdc_yaml = proj / "extra_cdc.yaml"
    cdc_yaml.write_text(
        yaml.safe_dump(
            {
                "rules": [
                    {
                        "rule_id": "CDC_YAML_DMUX",
                        "type": "BRIDGE",
                        "mode_scope": "ALL",
                        "view_scope": "INTERFACE",
                        "src_clk": "clk_axi_fab",
                        "dst_clk": "ddr_dfi_clk",
                        "template": "std_dmux_handshake",
                        "target_pattern": "u_ext_dmux",
                        "stages": 2,
                        "margin": 0.8,
                        "owner": "frank",
                        "reason": "External YAML CDC rule",
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    ex_sdc = proj / "exceptions" / "ext.sdc"
    ex_sdc.parent.mkdir(parents=True, exist_ok=True)
    ex_sdc.write_text(
        "# @id EX_YAML_01\n"
        "# @mode ALL\n"
        "# @stage ALL\n"
        "# @view INTERNAL\n"
        "# @owner frank\n"
        "# @reason External SDC exception\n"
        'set_false_path -from [get_cells -quiet "${_hier}u_ext_csr/cfg_q_reg*"]\n',
        encoding="utf-8",
    )

    wb = openpyxl.load_workbook(spec_p)
    ws5 = wb["5_IO_Timing"]
    ws5.append(
        [
            "IF_RGMII",
            "GPIO0",
            "IN",
            "ALL",
            "TEMPLATE",
            "clk_axi_fab",
            "TRUE",
            None,
            None,
            "",
            "rgmii_ddr",
            "",
            "RGMII template",
        ]
    )
    ws6 = wb["6_CDC"]
    ws6.append(
        [
            "INC_CDC",
            "INCLUDE",
            "ALL",
            "INTERFACE",
            "",
            "",
            "extra_cdc.yaml",
            "",
            None,
            None,
            None,
            "frank",
            "Include YAML",
        ]
    )
    ws7 = wb["7_Exceptions"]
    ws7.append(
        [
            "INC_EX",
            "FILE",
            "ALL",
            "ALL",
            "INTERNAL",
            "",
            "",
            "",
            "exceptions/ext.sdc",
            "frank",
            "Include SDC",
        ]
    )
    ws8 = wb["8_Clock_Groups"]
    ws8.append(
        [
            "CG_MERGE",
            "SYNC_MERGE",
            "ALL",
            "dom_pll_sys",
            "dom_ddr_dfi",
            "Merge DDR into sys",
        ]
    )
    ws8.append(
        ["CG_PHYS", "PHYS_EXCL", "ALL", "clk_axi_fab", "osc_32k", "Physical exclusion"]
    )
    wb.save(spec_p)

    spec = parse_excel(spec_p)
    out_dir = tmp_path / "out"
    res = build_project(spec, out_dir)
    assert not [i for i in res.lint_issues if i.severity == "ERROR"]

    sdc = (
        out_dir / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "CDC_YAML_DMUX" in sdc
    assert "EX_YAML_01" in sdc
    assert "u_ext_csr/cfg_q_reg*" in sdc
    assert "set_clock_groups -physically_exclusive -name CG_PHYS" in sdc
    assert "set_input_delay -clock [get_clocks vclk_clk_axi_fab] -clock_fall" in sdc


def test_cli_adhoc_ilm_cut_override(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)
    out_dir = tmp_path / "out"
    rc = cli_main(
        [
            "build",
            str(spec_p),
            "-o",
            str(out_dir),
            "--cut-name",
            "adhoc_ilm",
            "--cut",
            "u_cpu_sub=ilm",
        ]
    )
    assert rc == 0

    mf = yaml.safe_load((out_dir / "manifest.yaml").read_text(encoding="utf-8"))
    assert "adhoc_ilm" in mf["cuts"]
    assert mf["cuts"]["adhoc_ilm"]["partition_views"]["u_cpu_sub"] == "ilm"

    sdc = (
        out_dir / "synopsys" / "cuts" / "adhoc_ilm" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "EX_CPU_SHELL" in sdc
    assert "EX_CORE0_INT" not in sdc
    assert "LNK_CORE0_CLKEN" not in sdc


def test_remaining_linter_rules_l01_l02_l03_l04_l07_l08_l12(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)
    wb = openpyxl.load_workbook(spec_p)

    # SOC-L01 duplicate clock name
    wb["3_Macro_Clocks"].append(
        [
            "pll_sys",
            "ddr_phy",
            "PIN",
            "dup_pin",
            5.0,
            50.0,
            "dom_dup",
            "ALL",
            "ALL",
            "dup",
        ]
    )
    # SOC-L02 missing CRG mode & Pinmux scenario
    ws1 = wb["1_Overview"]
    ws1.append(["BAD_MODE", "NO_SUCH_CRG", "NO_SUCH_SCEN", "TRUE", "bad mode"])
    # SOC-L03 unmapped signal in pinmux scenario
    wb["5_IO_Timing"].append(
        [
            "IF_BAD_SIG",
            "MISSING_SIG",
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
            "",
        ]
    )
    # SOC-L04 derived clock referencing VIRTUAL macro clock
    wb["3_Macro_Clocks"].append(
        ["v_only_clk", "", "VIRTUAL", "", 10.0, 50.0, "dom_v", "ALL", "ALL", "virtual"]
    )
    wb["5_IO_Timing"].append(
        [
            "IF_BAD_DRV",
            "GPIO0",
            "OUT",
            "ALL",
            "SYS_SYNC",
            "v_only_clk",
            "FALSE",
            1.0,
            0.1,
            "SPI0_SCLK",
            "",
            "",
            "",
        ]
    )
    # SOC-L07 missing Owner/Reason
    wb["7_Exceptions"].append(
        [
            "EX_NO_OWNER",
            "FP",
            "ALL",
            "ALL",
            "INTERNAL",
            "cell:u_a/b*",
            "",
            "",
            "",
            "",
            "",
        ]
    )
    # SOC-L08 unknown Parent_Inst
    wb["2_Instances"].append(
        [
            "orphan_sub",
            "SUBSYS",
            "u_orphan",
            "missing_parent",
            "",
            "MANIFEST",
            "",
            "rtl",
            "",
        ]
    )
    # SOC-L12 CRG-to-CRG EXPAND link
    wb["2_Instances"].append(
        ["aux_crg", "CRG", "u_aux_crg", "", "", "MANIFEST", "", "", ""]
    )
    wb["4_Links"].append(
        [
            "LNK_BAD_EXP",
            "EXPAND_CLK",
            "ALL",
            "INTERFACE",
            "top_crg_wrap",
            "foo",
            "aux_crg",
            "zoe",
            "illegal",
        ]
    )

    wb.save(spec_p)
    spec = parse_excel(spec_p)
    res = build_project(spec, tmp_path / "out", strict=True)
    codes = {i.code for i in res.lint_issues if i.severity == "ERROR"}
    for expected in (
        "SOC-L01",
        "SOC-L02",
        "SOC-L03",
        "SOC-L04",
        "SOC-L07",
        "SOC-L08",
        "SOC-L12",
    ):
        assert expected in codes, (
            f"Missing expected error {expected}; got {sorted(codes)}"
        )


def test_review_fixes_regression(tmp_path: Path) -> None:
    import pytest
    from soc_sdc.cut_engine import SubsysNode, collect_active_cut_scope
    from soc_sdc.domain_solver import ClockRelations
    from soc_sdc.model import CutProfile, SubsysHandoff
    from soc_sdc.raw_importer import import_raw_sdc

    # 1. raw_importer balanced bracket handling for bus indices [0]
    raw = tmp_path / "bus.sdc"
    raw.write_text(
        'set_false_path -from [get_pins "u_ctrl/sig[0]"] -to [get_cells u_dst/reg\\[*\\]]\n',
        encoding="utf-8",
    )
    out_txt, _ = import_raw_sdc(raw, "u_sub/u_ip")
    assert r'"u_sub/u_ip/u_ctrl/sig\[0\]"' in out_txt
    assert '"u_sub/u_ip/u_dst/reg\\[*\\]"' in out_txt

    # 2. ClockRelations.async_sets does not emit duplicate cross-domain explicit pair
    rel = ClockRelations(
        domains={"c1": "d1", "c2": "d2"},
        explicit={frozenset(("c1", "c2"))},
    )
    sets = list(rel.async_sets([["c1"], ["c2"]]))
    assert sets == [[["c1"], ["c2"]]]

    # 3. Handoff macro clock under HARD_MACRO joins rel_hier, and ETM drops internal ALL PIN clocks
    proj = tmp_path / "proj"
    spec_p = build_v2_fixture_workspace(proj)
    spec = parse_excel(spec_p)
    node = SubsysNode(
        inst_id="cpu_sub",
        abs_hier="u_cpu_sub",
        rel_hier="u_cpu_sub",
        default_cut="rtl",
        handoff=SubsysHandoff(
            subsys_name="cpu_sub",
            hard_macros=[{"inst_id": "pll_cpu_macro", "rel_hier": "u_pll_cpu"}],
            macro_clocks=[
                {
                    "clk_name": "pll_cpu_int",
                    "inst_id": "pll_cpu_macro",
                    "target_type": "PIN",
                    "rel_pin_or_port": "clk_out",
                    "period_ns": 2.0,
                    "domain": "dom_cpu_pll",
                    "cut_scope": "ALL",
                }
            ],
        ),
    )
    sc_rtl = collect_active_cut_scope(
        spec, [node], CutProfile(name="all_rtl", default_view="rtl", force_default=True)
    )
    pll_mc = [m for m in sc_rtl.macro_clocks if m.clk_name == "pll_cpu_int"]
    assert len(pll_mc) == 1 and pll_mc[0].abs_hier == "u_cpu_sub/u_pll_cpu"

    sc_etm = collect_active_cut_scope(
        spec, [node], CutProfile(name="all_etm", default_view="etm", force_default=True)
    )
    assert not [m for m in sc_etm.macro_clocks if m.clk_name == "pll_cpu_int"]

    # 4. Invalid bare-token FP (SOC-L10) does NOT emit bare 'set_false_path'
    spec_l10 = parse_excel(
        build_v2_fixture_workspace(
            tmp_path / "proj_l10",
            extra_exceptions=[
                [
                    "EX_BARE_ONLY",
                    "FP",
                    "ALL",
                    "ALL",
                    "INTERNAL",
                    "bad_bare_tok",
                    "",
                    "",
                    "",
                    "eve",
                    "bad",
                ]
            ],
        )
    )
    out_l10 = tmp_path / "out_l10"
    build_project(spec_l10, out_l10)
    sdc_l10 = (
        out_l10 / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "# Skipped invalid FP exception 'EX_BARE_ONLY'" in sdc_l10
    assert "\nset_false_path\n" not in sdc_l10

    # 5. SYS_SYNC with Use_Vclk=FALSE & Derived_Clk_Signal uses clk_io_<if_id> in Section 9
    proj_drv = tmp_path / "proj_drv"
    spec_drv_p = build_v2_fixture_workspace(proj_drv)
    wb = openpyxl.load_workbook(spec_drv_p)
    wb["5_IO_Timing"].cell(2, 7, "FALSE")  # Use_Vclk = FALSE on IF_SPI0_MISO
    wb.save(spec_drv_p)
    out_drv = tmp_path / "out_drv"
    build_project(parse_excel(spec_drv_p), out_drv)
    sdc_drv = (
        out_drv / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_turbo.sdc"
    ).read_text(encoding="utf-8")
    assert "set_input_delay -clock [get_clocks clk_io_IF_SPI0_MISO]" in sdc_drv

    # 6. SUBSYS ALL_OTHER excludes PORT clock
    sub_p = tmp_path / "sub_clk_excl.xlsx"
    write_template_excel(sub_p, scope="SUBSYS")
    wb_s = openpyxl.load_workbook(sub_p)
    wb_s["3_Macro_Clocks"].append(
        ["sub_in_clk", "", "PORT", "clk_i", 10.0, 50.0, "dom_sub", "ALL", "ALL", ""]
    )
    wb_s["5_IO_Timing"].append(
        [
            "BB_ALL",
            "IN",
            "ALL_OTHER",
            "sub_in_clk",
            "FALSE",
            "50%",
            "0.1",
            "",
            "",
            "ALL",
            "",
        ]
    )
    wb_s.save(sub_p)
    out_sub = tmp_path / "out_sub_excl"
    build_project(parse_excel(sub_p), out_sub)
    sdc_sub = (
        out_sub / "synopsys" / "cuts" / "all_rtl" / "modes" / "func_default.sdc"
    ).read_text(encoding="utf-8")
    assert "clk_i" in sdc_sub and "remove_from_collection [all_inputs]" in sdc_sub

    # 7. excel_io rejects Period_ns <= 0
    bad_per_p = tmp_path / "bad_per.xlsx"
    write_template_excel(bad_per_p, scope="SUBSYS")
    wb_b = openpyxl.load_workbook(bad_per_p)
    wb_b["3_Macro_Clocks"].append(
        ["zero_clk", "", "VIRTUAL", "", 0.0, 50.0, "dom_z", "ALL", "ALL", ""]
    )
    wb_b.save(bad_per_p)
    with pytest.raises(ValueError, match="Period_ns must be > 0"):
        parse_excel(bad_per_p)
