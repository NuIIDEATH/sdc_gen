"""8-Sheet Excel specification template generator and strict parser for soc_sdc v2.0."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .model import (
    DEFAULT_DFT_PINMUX_MAP,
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
from .text_rules import parse_cdc_rules_yaml, parse_exceptions_sdc

_HDR_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_SEC_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
_HDR_FONT = Font(color="FFFFFF", bold=True, size=10)
_SEC_FONT = Font(color="1F4E78", bold=True, size=10)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _cell_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _cell_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s == "":
        return default
    if s in ("true", "1", "yes", "y"):
        return True
    if s in ("false", "0", "no", "n"):
        return False
    raise ValueError(f"Invalid boolean cell value: {val!r}")


def _cell_float_opt(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if s == "":
        return None
    return float(s)


def _cell_int(val: Any, default: int) -> int:
    if val is None:
        return default
    s = str(val).strip()
    if s == "":
        return default
    return int(float(s))


def _parse_dft_map(raw: str) -> dict[str, str]:
    out = dict(DEFAULT_DFT_PINMUX_MAP)
    if not raw.strip():
        return out
    for item in raw.split(","):
        tok = item.strip()
        if not tok or ":" not in tok:
            continue
        k, v = tok.split(":", 1)
        if k.strip() and v.strip():
            out[k.strip()] = v.strip()
    return out


def _style_header(ws: Any, row_idx: int, headers: list[str]) -> None:
    for col_idx, text in enumerate(headers, 1):
        cell = ws.cell(row=row_idx, column=col_idx, value=text)
        cell.fill = _HDR_FILL
        cell.font = _HDR_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = max(
            16, min(42, len(text) + 6)
        )


def _add_dv(
    ws: Any, col_letter: str, choices: list[str], start_row: int = 2, end_row: int = 200
) -> None:
    dv = DataValidation(
        type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True
    )
    ws.add_data_validation(dv)
    dv.add(f"{col_letter}{start_row}:{col_letter}{end_row}")


def write_template_excel(path: Path, scope: str = "CHIP_TOP") -> Path:
    """Create a styled 8-sheet soc_sdc v2.0 Excel template."""
    scope_u = scope.strip().upper()
    if scope_u not in ("CHIP_TOP", "SUBSYS"):
        raise ValueError(f"Unsupported scope '{scope}' (expected CHIP_TOP or SUBSYS)")

    wb = openpyxl.Workbook()

    # Sheet 1: 1_Overview
    ws1 = wb.active
    ws1.title = "1_Overview"
    _style_header(ws1, 1, ["Key", "Value", "Description"])
    kv_rows = [
        (
            "chip_name",
            "demo_soc" if scope_u == "CHIP_TOP" else "demo_subsys",
            "Chip or subsystem name",
        ),
        ("scope", scope_u, "CHIP_TOP or SUBSYS"),
        (
            "top_module",
            "demo_soc_top" if scope_u == "CHIP_TOP" else "demo_subsys_top",
            "RTL top module name",
        ),
        ("cdc_default_max_delay", 20.0, "Layer 1 async default max delay (ns)"),
        ("cdc_sync_margin", 0.8, "Default synchronizer margin factor"),
        (
            "cuts_file",
            "cuts.yaml" if scope_u == "CHIP_TOP" else "",
            "Optional external cuts.yaml path",
        ),
        ("dft_no_scan_en", "FALSE", "TRUE strips # @dft_scan_en case lines"),
        (
            "dft_pinmux_mode_map",
            ",".join(f"{k}:{v}" for k, v in DEFAULT_DFT_PINMUX_MAP.items()),
            "CRG DFT mode -> Pinmux dft_modes mapping",
        ),
        ("dft_emit_basic_clks", "FALSE", "TRUE emits isolated dft/basic_clks_<m>.sdc"),
        (
            "scan_clk_port",
            "scan_clk",
            "Top scan clock port when dft_emit_basic_clks=TRUE",
        ),
        ("scan_clk_period_ns", 20.0, "Simple dft_scan_clk period (ns)"),
        (
            "atspeed_use_func_clks",
            "TRUE",
            "Include func root clocks in atspeed_capture/mbist basic_clks",
        ),
        (
            "strip_internal_anchors",
            "TRUE",
            "Strip # @crg_* anchor comments from final SDC",
        ),
    ]
    for r_idx, (k, v, desc) in enumerate(kv_rows, 2):
        ws1.cell(row=r_idx, column=1, value=k)
        ws1.cell(row=r_idx, column=2, value=v)
        ws1.cell(row=r_idx, column=3, value=desc)

    sec_row = len(kv_rows) + 3
    sec_cell = ws1.cell(row=sec_row, column=1, value="# SECTION: MODE_MATRIX")
    sec_cell.font = _SEC_FONT
    sec_cell.fill = _SEC_FILL
    mm_hdr_row = sec_row + 1
    _style_header(
        ws1,
        mm_hdr_row,
        ["Chip_Mode", "CRG_Mode", "Pinmux_Scenario", "Active", "Description"],
    )
    ws1.cell(row=mm_hdr_row + 1, column=1, value="DEFAULT")
    ws1.cell(row=mm_hdr_row + 1, column=2, value="default")
    ws1.cell(
        row=mm_hdr_row + 1, column=3, value="FUNC_BASE" if scope_u == "CHIP_TOP" else ""
    )
    ws1.cell(row=mm_hdr_row + 1, column=4, value="TRUE")
    ws1.cell(row=mm_hdr_row + 1, column=5, value="Default functional mode")
    _add_dv(
        ws1, "D", ["TRUE", "FALSE"], start_row=mm_hdr_row + 1, end_row=mm_hdr_row + 50
    )
    ws1.freeze_panes = "A2"

    # Sheet 2: 2_Instances
    ws2 = wb.create_sheet("2_Instances")
    _style_header(
        ws2,
        1,
        [
            "Inst_ID",
            "Type",
            "Hier_Path",
            "Parent_Inst",
            "Manifest_or_File",
            "Integration_Mode",
            "Hier_Var_Name",
            "Default_Cut",
            "Notes",
        ],
    )
    _add_dv(
        ws2, "B", ["CRG", "PINMUX", "SUBSYS", "HARD_MACRO", "RAW_IP", "EXT_DFT_SDC"]
    )
    _add_dv(ws2, "F", ["MANIFEST", "HIER_VAR", "DIRECT"])
    _add_dv(ws2, "H", ["rtl", "ilm", "etm"])
    ws2.freeze_panes = "A2"

    # Sheet 3: 3_Macro_Clocks
    ws3 = wb.create_sheet("3_Macro_Clocks")
    _style_header(
        ws3,
        1,
        [
            "Clk_Name",
            "Inst_ID",
            "Target_Type",
            "Rel_Pin_or_Port",
            "Period_ns",
            "Duty_Pct",
            "Domain",
            "Mode_Scope",
            "Cut_Scope",
            "Notes",
        ],
    )
    _add_dv(ws3, "C", ["PIN", "PORT", "VIRTUAL"])
    _add_dv(ws3, "I", ["ALL", "ETM_ONLY"])
    ws3.freeze_panes = "A2"

    # Sheet 4: 4_Links
    ws4 = wb.create_sheet("4_Links")
    _style_header(
        ws4,
        1,
        [
            "Link_ID",
            "Kind",
            "Mode_Scope",
            "View_Scope",
            "CRG_Inst",
            "CRG_Signal",
            "Peer_Clk_or_Pattern",
            "Owner",
            "Reason",
        ],
    )
    _add_dv(ws4, "B", ["CLKEN", "EXT_HW_REQ"])
    _add_dv(ws4, "D", ["INTERNAL", "INTERFACE"])
    ws4.freeze_panes = "A2"

    # Sheet 5: 5_IO_Timing
    ws5 = wb.create_sheet("5_IO_Timing")
    if scope_u == "SUBSYS":
        _style_header(
            ws5,
            1,
            [
                "Rule_ID",
                "Direction",
                "Ports_or_ALL_OTHER",
                "Ref_Clock",
                "Is_Virtual",
                "Input_Max",
                "Input_Min",
                "Output_Max",
                "Output_Min",
                "Mode_Scope",
                "Notes",
            ],
        )
        _add_dv(ws5, "B", ["IN", "OUT", "INOUT"])
        _add_dv(ws5, "E", ["TRUE", "FALSE"])
    else:
        _style_header(
            ws5,
            1,
            [
                "If_ID",
                "Signal_or_Pad",
                "Direction",
                "Mode_Scope",
                "Timing_Type",
                "Ref_Clock",
                "Use_Vclk",
                "Max_Delay_ns",
                "Min_Delay_ns",
                "Derived_Clk_Signal",
                "Template_Name",
                "Template_Params",
                "Notes",
            ],
        )
        _add_dv(ws5, "C", ["IN", "OUT", "INOUT"])
        _add_dv(ws5, "E", ["ASYNC", "SYS_SYNC", "TEMPLATE"])
        _add_dv(ws5, "G", ["TRUE", "FALSE"])
    ws5.freeze_panes = "A2"

    # Sheet 6: 6_CDC
    ws6 = wb.create_sheet("6_CDC")
    _style_header(
        ws6,
        1,
        [
            "Rule_ID",
            "Type",
            "Mode_Scope",
            "View_Scope",
            "Src_Clk",
            "Dst_Clk",
            "Ref_or_Template_or_File",
            "Target_Pattern",
            "Stages",
            "Margin",
            "Bus_Factor",
            "Owner",
            "Reason",
        ],
    )
    _add_dv(ws6, "B", ["GLOBAL", "BRIDGE", "INST", "INCLUDE"])
    _add_dv(ws6, "D", ["INTERNAL", "INTERFACE"])
    ws6.freeze_panes = "A2"

    # Sheet 7: 7_Exceptions
    ws7 = wb.create_sheet("7_Exceptions")
    _style_header(
        ws7,
        1,
        [
            "Ex_ID",
            "Type",
            "Mode_Scope",
            "Stage_Scope",
            "View_Scope",
            "From",
            "Through",
            "To",
            "Value_or_SDC",
            "Owner",
            "Reason",
        ],
    )
    _add_dv(ws7, "B", ["FP", "MCP", "CASE", "RAW_SDC", "FILE"])
    _add_dv(ws7, "D", ["ALL", "PRE_CTS", "POST_CTS"])
    _add_dv(ws7, "E", ["INTERNAL", "INTERFACE"])
    ws7.freeze_panes = "A2"

    # Sheet 8: 8_Clock_Groups
    ws8 = wb.create_sheet("8_Clock_Groups")
    _style_header(
        ws8,
        1,
        ["Rule_ID", "Relation", "Mode_Scope", "Group_A", "Group_B", "Notes"],
    )
    _add_dv(ws8, "B", ["SYNC_MERGE", "ASYNC", "PHYS_EXCL", "LOG_EXCL"])
    ws8.freeze_panes = "A2"

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _iter_data_rows(ws: Any, start_row: int = 2) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for row in ws.iter_rows(min_row=start_row, values_only=True):
        if row is None or all(v is None or str(v).strip() == "" for v in row):
            continue
        first = _cell_str(row[0])
        if first.startswith("#"):
            continue
        rows.append(list(row))
    return rows


def _get_cell(row: list[Any], idx: int) -> Any:
    return row[idx] if idx < len(row) else None


def parse_excel(path: Path, *, expand_includes: bool = True) -> SocSdcSpec:
    """Parse an 8-sheet soc_sdc v2.0 Excel workbook into SocSdcSpec."""
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Excel spec not found: {path}")

    wb = openpyxl.load_workbook(path, data_only=True)
    required = ["1_Overview", "2_Instances", "5_IO_Timing", "6_CDC", "7_Exceptions"]
    missing = [s for s in required if s not in wb.sheetnames]
    if missing:
        raise ValueError(f"{path}: missing required sheet(s): {missing}")

    # 1_Overview: KV + MODE_MATRIX
    ws1 = wb["1_Overview"]
    kv: dict[str, Any] = {}
    modes: list[ModeRow] = []
    in_mode_matrix = False
    mode_header_seen = False
    for row in ws1.iter_rows(min_row=2, values_only=True):
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        c0 = _cell_str(row[0])
        if c0.upper().startswith("# SECTION: MODE_MATRIX"):
            in_mode_matrix = True
            mode_header_seen = False
            continue
        if not in_mode_matrix:
            if c0.startswith("#") or not c0:
                continue
            kv[c0.lower()] = _get_cell(list(row), 1)
        else:
            if c0.startswith("#"):
                continue
            if not mode_header_seen and c0.lower() == "chip_mode":
                mode_header_seen = True
                continue
            modes.append(
                ModeRow(
                    chip_mode=c0,
                    crg_mode=_cell_str(_get_cell(list(row), 1)) or "default",
                    pinmux_scenario=_cell_str(_get_cell(list(row), 2)),
                    active=_cell_bool(_get_cell(list(row), 3), True),
                    description=_cell_str(_get_cell(list(row), 4)),
                )
            )

    scope = _cell_str(kv.get("scope")).upper() or "CHIP_TOP"
    if scope not in ("CHIP_TOP", "SUBSYS"):
        raise ValueError(f"{path}: invalid 1_Overview scope '{scope}'")

    cdc_default_max = _cell_float_opt(kv.get("cdc_default_max_delay"))
    cdc_sync_margin = _cell_float_opt(kv.get("cdc_sync_margin"))
    scan_clk_period = _cell_float_opt(kv.get("scan_clk_period_ns"))

    chip_name = _cell_str(kv.get("chip_name")) or path.stem
    overview = OverviewConfig(
        chip_name=chip_name,
        scope=scope,
        top_module=_cell_str(kv.get("top_module")) or f"{chip_name}_top",
        cdc_default_max_delay=20.0 if cdc_default_max is None else cdc_default_max,
        cdc_sync_margin=0.8 if cdc_sync_margin is None else cdc_sync_margin,
        cuts_file=_cell_str(kv.get("cuts_file")),
        dft_no_scan_en=_cell_bool(kv.get("dft_no_scan_en"), False),
        dft_pinmux_mode_map=_parse_dft_map(_cell_str(kv.get("dft_pinmux_mode_map"))),
        dft_emit_basic_clks=_cell_bool(kv.get("dft_emit_basic_clks"), False),
        scan_clk_port=_cell_str(kv.get("scan_clk_port")),
        scan_clk_period_ns=20.0 if scan_clk_period is None else scan_clk_period,
        atspeed_use_func_clks=_cell_bool(kv.get("atspeed_use_func_clks"), True),
        strip_internal_anchors=_cell_bool(kv.get("strip_internal_anchors"), True),
    )

    # 2_Instances
    instances: list[InstanceSpec] = []
    for row in _iter_data_rows(wb["2_Instances"]):
        instances.append(
            InstanceSpec(
                inst_id=_cell_str(_get_cell(row, 0)),
                inst_type=_cell_str(_get_cell(row, 1)).upper(),
                hier_path=_cell_str(_get_cell(row, 2)),
                parent_inst=_cell_str(_get_cell(row, 3)),
                manifest_or_file=_cell_str(_get_cell(row, 4)),
                integration_mode=_cell_str(_get_cell(row, 5)).upper(),
                hier_var_name=_cell_str(_get_cell(row, 6)),
                default_cut=(_cell_str(_get_cell(row, 7)) or "rtl").lower(),
                notes=_cell_str(_get_cell(row, 8)),
            )
        )

    # 3_Macro_Clocks (optional)
    macro_clocks: list[MacroClockSpec] = []
    if "3_Macro_Clocks" in wb.sheetnames:
        for row in _iter_data_rows(wb["3_Macro_Clocks"]):
            clk_n = _cell_str(_get_cell(row, 0))
            per_v = _cell_float_opt(_get_cell(row, 4))
            duty_v = _cell_float_opt(_get_cell(row, 5))
            period_ns = 10.0 if per_v is None else per_v
            if period_ns <= 0.0:
                raise ValueError(
                    f"{path}: 3_Macro_Clocks '{clk_n}' Period_ns must be > 0 (got {period_ns})"
                )
            macro_clocks.append(
                MacroClockSpec(
                    clk_name=clk_n,
                    inst_id=_cell_str(_get_cell(row, 1)),
                    target_type=(_cell_str(_get_cell(row, 2)) or "PIN").upper(),
                    rel_pin_or_port=_cell_str(_get_cell(row, 3)),
                    period_ns=period_ns,
                    duty_pct=50.0 if duty_v is None else duty_v,
                    domain=_cell_str(_get_cell(row, 6)),
                    mode_scope=_cell_str(_get_cell(row, 7)) or "ALL",
                    cut_scope=(_cell_str(_get_cell(row, 8)) or "ALL").upper(),
                    notes=_cell_str(_get_cell(row, 9)),
                )
            )

    # 4_Links (optional)
    links: list[LinkSpec] = []
    if "4_Links" in wb.sheetnames:
        for row in _iter_data_rows(wb["4_Links"]):
            links.append(
                LinkSpec(
                    link_id=_cell_str(_get_cell(row, 0)),
                    kind=_cell_str(_get_cell(row, 1)).upper(),
                    mode_scope=_cell_str(_get_cell(row, 2)) or "ALL",
                    view_scope=(_cell_str(_get_cell(row, 3)) or "INTERNAL").upper(),
                    crg_inst=_cell_str(_get_cell(row, 4)),
                    crg_signal=_cell_str(_get_cell(row, 5)),
                    peer_clk_or_pattern=_cell_str(_get_cell(row, 6)),
                    owner=_cell_str(_get_cell(row, 7)),
                    reason=_cell_str(_get_cell(row, 8)),
                )
            )

    # 5_IO_Timing
    boundary_budgets: list[BoundaryBudgetSpec] = []
    pad_interfaces: list[PadInterfaceSpec] = []
    ws5 = wb["5_IO_Timing"]
    if scope == "SUBSYS":
        for row in _iter_data_rows(ws5):
            boundary_budgets.append(
                BoundaryBudgetSpec(
                    rule_id=_cell_str(_get_cell(row, 0)),
                    direction=(_cell_str(_get_cell(row, 1)) or "IN").upper(),
                    ports_or_all_other=_cell_str(_get_cell(row, 2)),
                    ref_clock=_cell_str(_get_cell(row, 3)),
                    is_virtual=_cell_bool(_get_cell(row, 4), False),
                    input_max=_cell_str(_get_cell(row, 5)),
                    input_min=_cell_str(_get_cell(row, 6)),
                    output_max=_cell_str(_get_cell(row, 7)),
                    output_min=_cell_str(_get_cell(row, 8)),
                    mode_scope=_cell_str(_get_cell(row, 9)) or "ALL",
                    notes=_cell_str(_get_cell(row, 10)),
                )
            )
    else:
        for row in _iter_data_rows(ws5):
            max_d = _cell_float_opt(_get_cell(row, 7))
            min_d = _cell_float_opt(_get_cell(row, 8))
            pad_interfaces.append(
                PadInterfaceSpec(
                    if_id=_cell_str(_get_cell(row, 0)),
                    signal_or_pad=_cell_str(_get_cell(row, 1)),
                    direction=(_cell_str(_get_cell(row, 2)) or "IN").upper(),
                    mode_scope=_cell_str(_get_cell(row, 3)) or "ALL",
                    timing_type=(_cell_str(_get_cell(row, 4)) or "SYS_SYNC").upper(),
                    ref_clock=_cell_str(_get_cell(row, 5)),
                    use_vclk=_cell_bool(_get_cell(row, 6), False),
                    max_delay_ns=max_d,
                    min_delay_ns=min_d,
                    derived_clk_signal=_cell_str(_get_cell(row, 9)),
                    template_name=_cell_str(_get_cell(row, 10)),
                    template_params=_cell_str(_get_cell(row, 11)),
                    notes=_cell_str(_get_cell(row, 12)),
                )
            )

    # 6_CDC
    included_files: list[str] = []
    cdc_rules: list[CdcRuleSpec] = []
    for row in _iter_data_rows(wb["6_CDC"]):
        rtype = (_cell_str(_get_cell(row, 1)) or "BRIDGE").upper()
        ref_val = _cell_str(_get_cell(row, 6))
        if rtype == "INCLUDE":
            if expand_includes:
                inc_path = (path.parent / ref_val).resolve()
                included_files.append(str(inc_path))
                cdc_rules.extend(
                    parse_cdc_rules_yaml(inc_path, origin="top", subsys_hier="")
                )
            else:
                cdc_rules.append(
                    CdcRuleSpec(
                        rule_id=_cell_str(_get_cell(row, 0)),
                        rule_type="INCLUDE",
                        mode_scope=_cell_str(_get_cell(row, 2)) or "ALL",
                        view_scope=(_cell_str(_get_cell(row, 3)) or "INTERNAL").upper(),
                        src_clk=_cell_str(_get_cell(row, 4)),
                        dst_clk=_cell_str(_get_cell(row, 5)),
                        ref_or_template_or_file=ref_val,
                        target_pattern=_cell_str(_get_cell(row, 7)),
                        stages=_cell_int(_get_cell(row, 8), 2),
                        margin=_cell_float_opt(_get_cell(row, 9)),
                        bus_factor=_cell_float_opt(_get_cell(row, 10)),
                        owner=_cell_str(_get_cell(row, 11)),
                        reason=_cell_str(_get_cell(row, 12)),
                    )
                )
            continue
        margin_v = _cell_float_opt(_get_cell(row, 9))
        bus_v = _cell_float_opt(_get_cell(row, 10))
        cdc_rules.append(
            CdcRuleSpec(
                rule_id=_cell_str(_get_cell(row, 0)),
                rule_type=rtype,
                mode_scope=_cell_str(_get_cell(row, 2)) or "ALL",
                view_scope=(_cell_str(_get_cell(row, 3)) or "INTERNAL").upper(),
                src_clk=_cell_str(_get_cell(row, 4)) or "ANY",
                dst_clk=_cell_str(_get_cell(row, 5)) or "ANY",
                ref_or_template_or_file=ref_val,
                target_pattern=_cell_str(_get_cell(row, 7)),
                stages=_cell_int(_get_cell(row, 8), 2),
                margin=margin_v,
                bus_factor=bus_v,
                owner=_cell_str(_get_cell(row, 11)),
                reason=_cell_str(_get_cell(row, 12)),
            )
        )

    # 7_Exceptions
    exceptions: list[ExceptionSpec] = []
    for row in _iter_data_rows(wb["7_Exceptions"]):
        ex_type = (_cell_str(_get_cell(row, 1)) or "FP").upper()
        val_or_sdc = _cell_str(_get_cell(row, 8))
        if ex_type == "FILE":
            if expand_includes:
                ex_path = (path.parent / val_or_sdc).resolve()
                included_files.append(str(ex_path))
                parsed_exs, _raw = parse_exceptions_sdc(
                    ex_path, origin="top", subsys_hier=""
                )
                exceptions.extend(parsed_exs)
            else:
                exceptions.append(
                    ExceptionSpec(
                        ex_id=_cell_str(_get_cell(row, 0)),
                        ex_type="FILE",
                        mode_scope=_cell_str(_get_cell(row, 2)) or "ALL",
                        stage_scope=(_cell_str(_get_cell(row, 3)) or "ALL").upper(),
                        view_scope=(_cell_str(_get_cell(row, 4)) or "INTERNAL").upper(),
                        from_obj=_cell_str(_get_cell(row, 5)),
                        through_obj=_cell_str(_get_cell(row, 6)),
                        to_obj=_cell_str(_get_cell(row, 7)),
                        value_or_sdc=val_or_sdc,
                        owner=_cell_str(_get_cell(row, 9)),
                        reason=_cell_str(_get_cell(row, 10)),
                    )
                )
            continue
        exceptions.append(
            ExceptionSpec(
                ex_id=_cell_str(_get_cell(row, 0)),
                ex_type=ex_type,
                mode_scope=_cell_str(_get_cell(row, 2)) or "ALL",
                stage_scope=(_cell_str(_get_cell(row, 3)) or "ALL").upper(),
                view_scope=(_cell_str(_get_cell(row, 4)) or "INTERNAL").upper(),
                from_obj=_cell_str(_get_cell(row, 5)),
                through_obj=_cell_str(_get_cell(row, 6)),
                to_obj=_cell_str(_get_cell(row, 7)),
                value_or_sdc=val_or_sdc,
                owner=_cell_str(_get_cell(row, 9)),
                reason=_cell_str(_get_cell(row, 10)),
            )
        )

    # 8_Clock_Groups (optional)
    clock_groups: list[ClockGroupRuleSpec] = []
    if "8_Clock_Groups" in wb.sheetnames:
        for row in _iter_data_rows(wb["8_Clock_Groups"]):
            clock_groups.append(
                ClockGroupRuleSpec(
                    rule_id=_cell_str(_get_cell(row, 0)),
                    relation=(_cell_str(_get_cell(row, 1)) or "ASYNC").upper(),
                    mode_scope=_cell_str(_get_cell(row, 2)) or "ALL",
                    group_a=_cell_str(_get_cell(row, 3)),
                    group_b=_cell_str(_get_cell(row, 4)),
                    notes=_cell_str(_get_cell(row, 5)),
                )
            )

    return SocSdcSpec(
        overview=overview,
        modes=modes,
        instances=instances,
        macro_clocks=macro_clocks,
        links=links,
        boundary_budgets=boundary_budgets,
        pad_interfaces=pad_interfaces,
        cdc_rules=cdc_rules,
        exceptions=exceptions,
        clock_groups=clock_groups,
        source_path=path,
        spec_sha256=_sha256_file(path),
        included_files=included_files,
    )


def _bool_cell(val: bool) -> str:
    return "TRUE" if val else "FALSE"


def write_excel_from_spec(spec: SocSdcSpec, path: Path) -> Path:
    """Write a complete styled 8-sheet Excel workbook from an in-memory SocSdcSpec."""
    out_path = Path(path)
    scope_u = spec.overview.scope.strip().upper()
    write_template_excel(out_path, scope=scope_u)

    wb = openpyxl.load_workbook(out_path)
    ov = spec.overview

    # Sheet 1: 1_Overview KV + MODE_MATRIX
    ws1 = wb["1_Overview"]
    dft_map_str = ",".join(f"{k}:{v}" for k, v in ov.dft_pinmux_mode_map.items())
    kv_updates: dict[str, Any] = {
        "chip_name": ov.chip_name,
        "scope": scope_u,
        "top_module": ov.top_module,
        "cdc_default_max_delay": ov.cdc_default_max_delay,
        "cdc_sync_margin": ov.cdc_sync_margin,
        "cuts_file": ov.cuts_file,
        "dft_no_scan_en": _bool_cell(ov.dft_no_scan_en),
        "dft_pinmux_mode_map": dft_map_str,
        "dft_emit_basic_clks": _bool_cell(ov.dft_emit_basic_clks),
        "scan_clk_port": ov.scan_clk_port,
        "scan_clk_period_ns": ov.scan_clk_period_ns,
        "atspeed_use_func_clks": _bool_cell(ov.atspeed_use_func_clks),
        "strip_internal_anchors": _bool_cell(ov.strip_internal_anchors),
    }
    mm_hdr_row = None
    for r_idx in range(2, ws1.max_row + 1):
        c0 = _cell_str(ws1.cell(r_idx, 1).value)
        if c0.upper().startswith("# SECTION: MODE_MATRIX"):
            mm_hdr_row = r_idx + 1
            break
        if c0.lower() in kv_updates:
            ws1.cell(r_idx, 2, kv_updates[c0.lower()])

    if mm_hdr_row is not None:
        # Clear default example row(s) after MODE_MATRIX header
        if ws1.max_row > mm_hdr_row:
            ws1.delete_rows(mm_hdr_row + 1, ws1.max_row - mm_hdr_row)
        for m_idx, mr in enumerate(spec.modes, 1):
            r = mm_hdr_row + m_idx
            ws1.cell(r, 1, mr.chip_mode)
            ws1.cell(r, 2, mr.crg_mode)
            ws1.cell(r, 3, mr.pinmux_scenario)
            ws1.cell(r, 4, _bool_cell(mr.active))
            ws1.cell(r, 5, mr.description)

    # Sheet 2: 2_Instances
    ws2 = wb["2_Instances"]
    for inst in spec.instances:
        ws2.append(
            [
                inst.inst_id,
                inst.inst_type,
                inst.hier_path,
                inst.parent_inst,
                inst.manifest_or_file,
                inst.integration_mode,
                inst.hier_var_name,
                inst.default_cut,
                inst.notes,
            ]
        )

    # Sheet 3: 3_Macro_Clocks
    ws3 = wb["3_Macro_Clocks"]
    for mc in spec.macro_clocks:
        ws3.append(
            [
                mc.clk_name,
                mc.inst_id,
                mc.target_type,
                mc.rel_pin_or_port,
                mc.period_ns,
                mc.duty_pct,
                mc.domain,
                mc.mode_scope,
                mc.cut_scope,
                mc.notes,
            ]
        )

    # Sheet 4: 4_Links
    ws4 = wb["4_Links"]
    for lk in spec.links:
        ws4.append(
            [
                lk.link_id,
                lk.kind,
                lk.mode_scope,
                lk.view_scope,
                lk.crg_inst,
                lk.crg_signal,
                lk.peer_clk_or_pattern,
                lk.owner,
                lk.reason,
            ]
        )

    # Sheet 5: 5_IO_Timing
    ws5 = wb["5_IO_Timing"]
    if scope_u == "SUBSYS":
        for bb in spec.boundary_budgets:
            ws5.append(
                [
                    bb.rule_id,
                    bb.direction,
                    bb.ports_or_all_other,
                    bb.ref_clock,
                    _bool_cell(bb.is_virtual),
                    bb.input_max,
                    bb.input_min,
                    bb.output_max,
                    bb.output_min,
                    bb.mode_scope,
                    bb.notes,
                ]
            )
    else:
        for pi in spec.pad_interfaces:
            ws5.append(
                [
                    pi.if_id,
                    pi.signal_or_pad,
                    pi.direction,
                    pi.mode_scope,
                    pi.timing_type,
                    pi.ref_clock,
                    _bool_cell(pi.use_vclk),
                    pi.max_delay_ns,
                    pi.min_delay_ns,
                    pi.derived_clk_signal,
                    pi.template_name,
                    pi.template_params,
                    pi.notes,
                ]
            )

    # Sheet 6: 6_CDC
    ws6 = wb["6_CDC"]
    for rule in spec.cdc_rules:
        ws6.append(
            [
                rule.rule_id,
                rule.rule_type,
                rule.mode_scope,
                rule.view_scope,
                rule.src_clk,
                rule.dst_clk,
                rule.ref_or_template_or_file,
                rule.target_pattern,
                rule.stages,
                rule.margin,
                rule.bus_factor,
                rule.owner,
                rule.reason,
            ]
        )

    # Sheet 7: 7_Exceptions
    ws7 = wb["7_Exceptions"]
    for ex in spec.exceptions:
        ws7.append(
            [
                ex.ex_id,
                ex.ex_type,
                ex.mode_scope,
                ex.stage_scope,
                ex.view_scope,
                ex.from_obj,
                ex.through_obj,
                ex.to_obj,
                ex.value_or_sdc,
                ex.owner,
                ex.reason,
            ]
        )

    # Sheet 8: 8_Clock_Groups
    ws8 = wb["8_Clock_Groups"]
    for cg in spec.clock_groups:
        ws8.append(
            [
                cg.rule_id,
                cg.relation,
                cg.mode_scope,
                cg.group_a,
                cg.group_b,
                cg.notes,
            ]
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path
