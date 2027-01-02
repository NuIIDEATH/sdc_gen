"""Tests for interactive Excel template linkages, conditional auto-masking, and round-trip safety."""

from __future__ import annotations

from pathlib import Path

import openpyxl

from soc_sdc.excel_io import parse_excel, write_excel_from_spec, write_template_excel
from soc_sdc.model import (
    BoundaryBudgetSpec,
    CdcRuleSpec,
    ClockGroupRuleSpec,
    ExceptionSpec,
    InstanceSpec,
    LinkSpec,
    MacroClockSpec,
    ModeRow,
    OverviewConfig,
    PadInterfaceSpec,
    SocSdcSpec,
)


def _cf_rules_for_sheet(ws: openpyxl.worksheet.worksheet.Worksheet) -> list[tuple[str, list[str], str | None]]:
    out: list[tuple[str, list[str], str | None]] = []
    for cf in ws.conditional_formatting:
        sqref = str(cf.sqref)
        for rule in cf.rules:
            fill_rgb = None
            if rule.dxf and rule.dxf.fill and rule.dxf.fill.start_color:
                fill_rgb = rule.dxf.fill.start_color.rgb
            out.append((sqref, list(rule.formula), fill_rgb))
    return out


def _dv_map_for_sheet(ws: openpyxl.worksheet.worksheet.Worksheet) -> dict[str, openpyxl.worksheet.datavalidation.DataValidation]:
    return {str(dv.sqref): dv for dv in ws.data_validations.dataValidation}


def test_chip_top_template_linkages_and_auto_masking(tmp_path: Path) -> None:
    xlsx = tmp_path / "chip_top_tpl.xlsx"
    write_template_excel(xlsx, scope="CHIP_TOP")

    # Reload via openpyxl to verify XML serialization integrity
    wb = openpyxl.load_workbook(xlsx)
    assert "_Lists" in wb.sheetnames
    ws_lists = wb["_Lists"]
    assert ws_lists.sheet_state == "hidden"
    assert ws_lists["A2"].value == "ALL"
    assert "1_Overview" in str(ws_lists["A3"].value)
    assert "3_Macro_Clocks" in str(ws_lists["D2"].value)
    assert ws_lists["E2"].value == "ANY"
    assert ws_lists["F2"].value == "ASYNC"
    assert '"dom:"&' in str(ws_lists["G2"].value)

    # Excel XML limits on all DataValidations
    for name in wb.sheetnames:
        ws = wb[name]
        for dv in ws.data_validations.dataValidation:
            if dv.promptTitle:
                assert len(dv.promptTitle) <= 32, f"{name}: promptTitle too long"
            if dv.prompt:
                assert len(dv.prompt) <= 255, f"{name}: prompt too long"
            if dv.formula1 and dv.formula1.startswith('"'):
                assert len(dv.formula1) <= 255, f"{name}: inline DV list > 255 chars"

    # 1_Overview: Legend + KV masking + MODE_MATRIX dropdowns & masking
    ws1 = wb["1_Overview"]
    assert ws1["G1"].value == "Cell Color Legend"
    dv1 = _dv_map_for_sheet(ws1)
    assert "B18:B67" in dv1 and dv1["B18:B67"].showErrorMessage is False
    assert "C18:C67" in dv1 and dv1["C18:C67"].showErrorMessage is False
    cf1 = _cf_rules_for_sheet(ws1)
    assert any('UPPER($B$3)="SUBSYS"' in f for _, fs, _ in cf1 for f in fs)
    assert any('UPPER($B$10)<>"TRUE"' in f for _, fs, _ in cf1 for f in fs)
    assert any('UPPER($D18)="FALSE"' in f for _, fs, _ in cf1 for f in fs)
    assert any("COUNTIF($A$18:$A$67,$A18)>1" in f for _, fs, _ in cf1 for f in fs)

    # 2_Instances: Cross-row Parent_Inst dropdown + role auto-masking + duplicate/self-parent guards
    ws2 = wb["2_Instances"]
    dv2 = _dv_map_for_sheet(ws2)
    assert dv2["D2:D200"].formula1 == "=$A$2:$A$200"
    assert dv2["D2:D200"].showErrorMessage is False
    cf2 = _cf_rules_for_sheet(ws2)
    assert any(sq == "A2:A200" and any("COUNTIF($A$2:$A$200,$A2)>1" in f for f in fs) for sq, fs, _ in cf2)
    assert any(sq == "D2:D200" and any("$D2=$A2" in f for f in fs) for sq, fs, _ in cf2)
    assert any(sq == "E2:E200" and any('UPPER($B2)="HARD_MACRO"' in f for f in fs) for sq, fs, _ in cf2)
    assert any(sq == "G2:G200" and any('UPPER($F2)="HIER_VAR"' in f for f in fs) for sq, fs, _ in cf2)
    assert any(sq == "H2:H200" and any('UPPER($B2)<>"SUBSYS"' in f for f in fs) for sq, fs, _ in cf2)
    assert any(sq == "C2:C200" and any('UPPER($B2)="EXT_DFT_SDC"' in f for f in fs) for sq, fs, _ in cf2)

    # 3_Macro_Clocks: Cross-sheet Inst_ID, Duty/Domain/Mode_Scope dropdowns + VIRTUAL/PORT masking
    ws3 = wb["3_Macro_Clocks"]
    dv3 = _dv_map_for_sheet(ws3)
    assert dv3["B2:B200"].formula1 == "='2_Instances'!$A$2:$A$200"
    assert dv3["F2:F200"].showErrorMessage is False
    assert dv3["G2:G200"].formula1 == "=$G$2:$G$200"
    assert dv3["H2:H200"].formula1.startswith("=_Lists!$A$2:$A$")
    cf3 = _cf_rules_for_sheet(ws3)
    assert any(sq == "B2:B200" and any('UPPER($C2)="VIRTUAL"' in f for f in fs) for sq, fs, _ in cf3)
    assert any(sq == "D2:D200" and any('UPPER($C2)="VIRTUAL"' in f for f in fs) for sq, fs, _ in cf3)

    # 4_Links: Cross-sheet CRG_Inst, Mode_Scope, and Peer_Clk_or_Pattern dropdowns
    ws4 = wb["4_Links"]
    dv4 = _dv_map_for_sheet(ws4)
    assert dv4["E2:E200"].formula1 == "='2_Instances'!$A$2:$A$200"
    assert dv4["C2:C200"].formula1.startswith("=_Lists!$A$2:$A$")
    assert dv4["G2:G200"].formula1.startswith("=_Lists!$F$2:$F$")

    # 5_IO_Timing (CHIP_TOP): ASYNC / SYS_SYNC / TEMPLATE masking + Ref_Clock/template dropdowns
    ws5 = wb["5_IO_Timing"]
    dv5 = _dv_map_for_sheet(ws5)
    assert dv5["D2:D200"].formula1.startswith("=_Lists!$A$2:$A$")
    assert dv5["F2:F200"].formula1.startswith("=_Lists!$D$2:$D$")
    assert dv5["K2:K200"].formula1.startswith("=_Lists!$C$2:$C$")
    cf5 = _cf_rules_for_sheet(ws5)
    assert any(sq == "H2:L200" and any('UPPER($E2)="ASYNC"' in f for f in fs) for sq, fs, _ in cf5)
    assert any(sq == "K2:L200" and any('UPPER($E2)="SYS_SYNC"' in f for f in fs) for sq, fs, _ in cf5)
    assert any(sq == "H2:I200" and any('UPPER($E2)="TEMPLATE"' in f for f in fs) for sq, fs, _ in cf5)

    # 6_CDC: INCLUDE / GLOBAL / QUASI_STATIC / GRAY_PTR masking + clock/stages/margin dropdowns
    ws6 = wb["6_CDC"]
    dv6 = _dv_map_for_sheet(ws6)
    assert dv6["E2:E200"].formula1.startswith("=_Lists!$E$2:$E$")
    assert dv6["F2:F200"].formula1.startswith("=_Lists!$E$2:$E$")
    assert dv6["G2:G200"].formula1.startswith("=_Lists!$B$2:$B$")
    assert "I2:I200" in dv6 and "J2:J200" in dv6
    cf6 = _cf_rules_for_sheet(ws6)
    assert any(sq == "C2:F200" and any('UPPER($B2)="INCLUDE"' in f for f in fs) for sq, fs, _ in cf6)
    assert any(sq == "H2:H200" and any('UPPER($B2)="GLOBAL"' in f for f in fs) for sq, fs, _ in cf6)
    assert any(sq == "I2:K200" and any('QUASI_STATIC' in f for f in fs) for sq, fs, _ in cf6)
    assert any(sq == "K2:K200" and any('GRAY_PTR' in f for f in fs) for sq, fs, _ in cf6)

    # 7_Exceptions: FILE / RAW_SDC / CASE masking + clock/value dropdowns
    ws7 = wb["7_Exceptions"]
    dv7 = _dv_map_for_sheet(ws7)
    for col in ("F", "G", "H"):
        assert dv7[f"{col}2:{col}200"].formula1.startswith("=_Lists!$D$2:$D$")
    assert "I2:I200" in dv7 and dv7["I2:I200"].showErrorMessage is False
    cf7 = _cf_rules_for_sheet(ws7)
    assert any(sq == "C2:H200" and any('UPPER($B2)="FILE"' in f for f in fs) for sq, fs, _ in cf7)
    assert any(sq == "F2:H200" and any('UPPER($B2)="RAW_SDC"' in f for f in fs) for sq, fs, _ in cf7)
    assert any(sq == "F2:G200" and any('UPPER($B2)="CASE"' in f for f in fs) for sq, fs, _ in cf7)

    # 8_Clock_Groups: dom:<domain> dynamic dropdowns
    ws8 = wb["8_Clock_Groups"]
    dv8 = _dv_map_for_sheet(ws8)
    assert dv8["D2:D200"].formula1.startswith("=_Lists!$G$2:$G$")
    assert dv8["E2:E200"].formula1.startswith("=_Lists!$G$2:$G$")

    # Ensure parse_excel ignores legend & hidden _Lists cleanly
    spec = parse_excel(xlsx)
    assert spec.overview.scope == "CHIP_TOP"
    assert len(spec.modes) == 1
    assert spec.modes[0].chip_mode == "DEFAULT"


def test_subsys_template_direction_masking(tmp_path: Path) -> None:
    xlsx = tmp_path / "subsys_tpl.xlsx"
    write_template_excel(xlsx, scope="SUBSYS")

    wb = openpyxl.load_workbook(xlsx)
    ws5 = wb["5_IO_Timing"]
    cf5 = _cf_rules_for_sheet(ws5)
    assert any(sq == "F2:G200" and any('UPPER($B2)="OUT"' in f for f in fs) for sq, fs, _ in cf5)
    assert any(sq == "H2:I200" and any('UPPER($B2)="IN"' in f for f in fs) for sq, fs, _ in cf5)

    dv5 = _dv_map_for_sheet(ws5)
    assert dv5["C2:C200"].showErrorMessage is False
    assert dv5["D2:D200"].formula1.startswith("=_Lists!$D$2:$D$")
    for dcol in ("F", "G", "H", "I"):
        assert f"{dcol}2:{dcol}200" in dv5 and dv5[f"{dcol}2:{dcol}200"].showErrorMessage is False
    assert dv5["J2:J200"].formula1.startswith("=_Lists!$A$2:$A$")

    spec = parse_excel(xlsx)
    assert spec.overview.scope == "SUBSYS"


def test_write_excel_from_spec_leaves_masked_cells_clean_and_roundtrips(
    tmp_path: Path,
) -> None:
    spec = SocSdcSpec(
        overview=OverviewConfig(chip_name="link_soc", scope="CHIP_TOP", top_module="link_soc_top"),
        modes=[
            ModeRow("NOM", "NOM", "func_default", True, "Nominal"),
            ModeRow("LP", "LP", "func_default", False, "Disabled mode"),
        ],
        instances=[
            InstanceSpec("top_crg", "CRG", "", "", "crg/manifest.yaml", "MANIFEST"),
            InstanceSpec("ddr_phy", "HARD_MACRO", "u_ddr", "", "", "", "", "rtl", "PHY"),
            InstanceSpec("cpu_sub", "SUBSYS", "u_cpu", "", "cpu_handoff.yaml", "MANIFEST", "", "ilm"),
            InstanceSpec("eth_ip", "RAW_IP", "u_eth", "", "eth.sdc", "DIRECT", "LEFTOVER_VAR"),
        ],
        macro_clocks=[
            MacroClockSpec("vclk_dbg", "ignored_inst", "VIRTUAL", "ignored_pin", 10.0, 50.0, "dom_v"),
            MacroClockSpec("ext_osc", "ignored_inst", "PORT", "osc_in", 40.0, 50.0, "dom_osc"),
        ],
        links=[
            LinkSpec("L1", "CLKEN", "ALL", "INTERNAL", "top_crg", "clken_apb", "u_apb/*", "alice", "MCP"),
        ],
        pad_interfaces=[
            PadInterfaceSpec("IF_GPIO", "GPIO0", "INOUT", "ALL", "ASYNC", "stale_clk", False, 1.0, 0.2),
            PadInterfaceSpec("IF_SPI", "SPI_MISO", "IN", "ALL", "SYS_SYNC", "clk_spi", True, 2.0, 0.4, "SPI_CLK", "stale_tpl", "a=1"),
        ],
        cdc_rules=[
            CdcRuleSpec("C_GLOB", "GLOBAL", "ALL", "INTERNAL", "ANY", "ANY", "*SYNC2FF*", "stale_pat", 2, 0.8, 1.5, "bob", "2FF"),
            CdcRuleSpec("C_QS", "INST", "ALL", "INTERNAL", "ANY", "clk_dst", "QUASI_STATIC", "u_cfg*", 2, 0.8, None, "bob", "static"),
            CdcRuleSpec("C_INC", "INCLUDE", "ALL", "INTERNAL", "ANY", "ANY", "cdc_extra.yaml", "", 2, None, None, "", ""),
        ],
        exceptions=[
            ExceptionSpec("E_CASE", "CASE", "ALL", "ALL", "INTERNAL", "stale_f", "stale_t", "pin:u_a/sel", "0", "carol", "mux"),
            ExceptionSpec("E_RAW", "RAW_SDC", "ALL", "ALL", "INTERNAL", "stale_f", "", "stale_to", "set_false_path -from [get_ports rst_n]", "carol", "rst"),
            ExceptionSpec("E_FILE", "FILE", "ALL", "ALL", "INTERNAL", "", "", "", "exceptions/extra.sdc", "", ""),
        ],
        clock_groups=[
            ClockGroupRuleSpec("CG1", "ASYNC", "ALL", "dom:a", "dom:b", "async"),
        ],
    )

    out_xlsx = tmp_path / "from_spec.xlsx"
    write_excel_from_spec(spec, out_xlsx)

    wb = openpyxl.load_workbook(out_xlsx)
    assert "_Lists" in wb.sheetnames
    # Masked cells must be blank (no accidental red conflict alerts!)
    ws2 = wb["2_Instances"]
    assert ws2["H2"].value in (None, "")  # CRG Default_Cut blank
    assert ws2["H3"].value in (None, "")  # HARD_MACRO Default_Cut blank
    assert ws2["H4"].value == "ilm"       # SUBSYS Default_Cut preserved
    assert ws2["G5"].value in (None, "")  # RAW_IP+DIRECT Hier_Var_Name blank

    ws3 = wb["3_Macro_Clocks"]
    assert ws3["B2"].value in (None, "")  # VIRTUAL Inst_ID blank
    assert ws3["D2"].value in (None, "")  # VIRTUAL Rel_Pin blank
    assert ws3["B3"].value in (None, "")  # PORT Inst_ID blank
    assert ws3["D3"].value == "osc_in"    # PORT Rel_Pin preserved

    ws5 = wb["5_IO_Timing"]
    for col in ("F", "G", "H", "I", "J", "K", "L"):
        assert ws5[f"{col}2"].value in (None, "")  # ASYNC F:L blank
    assert ws5["K3"].value in (None, "")  # SYS_SYNC Template_Name blank

    ws6 = wb["6_CDC"]
    assert ws6["E2"].value in (None, "")  # GLOBAL Src_Clk blank
    assert ws6["H2"].value in (None, "")  # GLOBAL Target_Pattern blank
    assert ws6["I2"].value is None        # GLOBAL Stages blank
    assert ws6["I3"].value is None        # QUASI_STATIC Stages blank
    assert ws6["C4"].value in (None, "")  # INCLUDE Mode_Scope blank

    ws7 = wb["7_Exceptions"]
    assert ws7["F2"].value in (None, "")  # CASE From blank
    assert ws7["G2"].value in (None, "")  # CASE Through blank
    assert ws7["H2"].value == "pin:u_a/sel"
    assert ws7["F3"].value in (None, "")  # RAW_SDC From blank
    assert ws7["C4"].value in (None, "")  # FILE Mode_Scope blank

    # Lossless parse round-trip (expand_includes=False so INCLUDE/FILE stay intact)
    rt = parse_excel(out_xlsx, expand_includes=False)
    assert len(rt.modes) == 2
    assert rt.modes[1].active is False
    assert rt.instances[2].default_cut == "ilm"
    assert rt.cdc_rules[0].src_clk == "ANY"
    assert rt.cdc_rules[0].stages == 2
    assert rt.cdc_rules[2].rule_type == "INCLUDE"
    assert rt.exceptions[2].ex_type == "FILE"


def test_subsys_write_excel_from_spec_masks_opposite_direction(tmp_path: Path) -> None:
    spec = SocSdcSpec(
        overview=OverviewConfig(chip_name="cpu_sub", scope="SUBSYS", top_module="cpu_sub_top"),
        modes=[ModeRow("DEFAULT", "default", "", True)],
        boundary_budgets=[
            BoundaryBudgetSpec("B_IN", "IN", "in_bus*", "clk_cpu", False, "60%", "10%", "stale", "stale"),
            BoundaryBudgetSpec("B_OUT", "OUT", "out_bus*", "clk_cpu", False, "stale", "stale", "55%", "5%"),
        ],
    )
    out_xlsx = tmp_path / "sub_from_spec.xlsx"
    write_excel_from_spec(spec, out_xlsx)

    wb = openpyxl.load_workbook(out_xlsx)
    ws5 = wb["5_IO_Timing"]
    assert ws5["F2"].value == "60%"
    assert ws5["H2"].value in (None, "")
    assert ws5["I2"].value in (None, "")
    assert ws5["F3"].value in (None, "")
    assert ws5["G3"].value in (None, "")
    assert ws5["H3"].value == "55%"
