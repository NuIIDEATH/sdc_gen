"""8-Sheet Excel specification template generator and strict parser for soc_sdc v2.0."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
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
_MASK_FILL = PatternFill(start_color="E5E7EB", end_color="E5E7EB", fill_type="solid")
_REQ_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
_ERR_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
_LEG_HDR_FILL = PatternFill(start_color="334155", end_color="334155", fill_type="solid")

_HDR_FONT = Font(color="FFFFFF", bold=True, size=10)
_SEC_FONT = Font(color="1F4E78", bold=True, size=10)
_MASK_FONT = Font(color="9CA3AF", italic=True, strike=True, size=10)
_ERR_FONT = Font(color="B91C1C", bold=True, strike=True, size=10)
_REQ_FONT = Font(color="92400E", bold=True, size=10)
_KEY_FONT = Font(color="0F172A", bold=True, size=10)
_DESC_FONT = Font(color="475569", size=10)

_THIN_SIDE = Side(style="thin", color="D1D5DB")
_HDR_SIDE = Side(style="thin", color="0F2942")
_CELL_BORDER = Border(
    left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE
)
_HDR_BORDER = Border(
    left=_HDR_SIDE, right=_HDR_SIDE, top=_HDR_SIDE, bottom=_HDR_SIDE
)

_DATA_END_ROW = 200
_MODE_ROWS = 50
_BUILTIN_CDC_CHOICES: tuple[str, ...] = (
    "std_async_fifo",
    "std_dmux_handshake",
    "arm_adb400",
    "axi_async_bridge",
    "example_custom_cdc",
    "GRAY_PTR",
    "DMUX_DATA",
    "QUASI_STATIC",
)
_BUILTIN_IO_TEMPLATES: tuple[str, ...] = (
    "rgmii_ddr",
    "spi_master",
    "i2c_od",
    "example_custom_io",
)
_CRG_MODE_PRESETS: list[str] = ["default", "LP", "MID", "NOM", "TURBO"]
_PCT_DELAY_PRESETS: list[str] = ["60%", "50%", "40%", "30%", "20%", "10%", "0%"]
_DUTY_PRESETS: list[str] = ["50", "45", "55", "40", "60"]
_STAGE_PRESETS: list[str] = ["2", "3", "4"]
_MARGIN_PRESETS: list[str] = ["0.8", "0.75", "0.7", "0.85", "0.9", "1.0"]
_EX_VALUE_PRESETS: list[str] = [
    "-hold",
    "-setup",
    "0",
    "1",
    "2",
    "2:1",
    "3",
    "3:2",
    "4",
    "4:3",
]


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


def _style_header(
    ws: Any,
    row_idx: int,
    headers: list[str],
    *,
    widths: dict[int, int] | None = None,
    comments: dict[int, str] | None = None,
) -> None:
    ws.row_dimensions[row_idx].height = 24
    for col_idx, text in enumerate(headers, 1):
        cell = ws.cell(row=row_idx, column=col_idx, value=text)
        cell.fill = _HDR_FILL
        cell.font = _HDR_FONT
        cell.border = _HDR_BORDER
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
        default_w = max(16, min(42, len(text) + 6))
        target_w = widths.get(col_idx, default_w) if widths else default_w
        col_dim = ws.column_dimensions[get_column_letter(col_idx)]
        col_dim.width = max(col_dim.width or 0, target_w)
        if comments and col_idx in comments:
            cell.comment = Comment(comments[col_idx], "soc_sdc")


def _add_dv(
    ws: Any,
    col_letter: str,
    choices: list[str] | str,
    start_row: int = 2,
    end_row: int = _DATA_END_ROW,
    *,
    strict: bool = True,
    prompt_title: str = "",
    prompt: str = "",
) -> None:
    formula = (
        choices
        if isinstance(choices, str)
        else '"' + ",".join(choices) + '"'
    )
    dv = DataValidation(
        type="list",
        formula1=formula,
        allow_blank=True,
        showDropDown=False,
        showErrorMessage=strict,
        errorStyle="stop" if strict else "information",
    )
    if prompt_title or prompt:
        dv.showInputMessage = True
        dv.promptTitle = prompt_title[:32]
        dv.prompt = prompt[:255]
    ws.add_data_validation(dv)
    dv.add(f"{col_letter}{start_row}:{col_letter}{end_row}")


def _add_mask_rules(
    ws: Any,
    start_col: str,
    end_col: str,
    start_row: int,
    end_row: int,
    cond_formula: str,
    *,
    error_on_filled: bool = True,
    nonempty_expr: str | None = None,
) -> None:
    """Apply conditional gray-mask (and optional red conflict highlight when filled)."""
    sqref = f"{start_col}{start_row}:{end_col}{end_row}"
    top_left = f"{start_col}{start_row}"
    if error_on_filled:
        check_filled = nonempty_expr or f'{top_left}<>""'
        ws.conditional_formatting.add(
            sqref,
            FormulaRule(
                formula=[f"AND({cond_formula},{check_filled})"],
                stopIfTrue=True,
                fill=_ERR_FILL,
                font=_ERR_FONT,
            ),
        )
    ws.conditional_formatting.add(
        sqref,
        FormulaRule(
            formula=[cond_formula],
            stopIfTrue=True,
            fill=_MASK_FILL,
            font=_MASK_FONT,
        ),
    )


def _add_required_rule(
    ws: Any,
    col: str,
    start_row: int,
    end_row: int,
    when_formula: str,
) -> None:
    """Highlight blank cells in soft amber when required by the active row's selection."""
    sqref = f"{col}{start_row}:{col}{end_row}"
    top_left = f"{col}{start_row}"
    ws.conditional_formatting.add(
        sqref,
        FormulaRule(
            formula=[f'AND({when_formula},{top_left}="")'],
            stopIfTrue=False,
            fill=_REQ_FILL,
        ),
    )


def _add_invalid_rule(
    ws: Any,
    col: str,
    start_row: int,
    end_row: int,
    cond_formula: str,
) -> None:
    """Highlight invalid combinations or out-of-range values in soft red."""
    sqref = f"{col}{start_row}:{col}{end_row}"
    ws.conditional_formatting.add(
        sqref,
        FormulaRule(
            formula=[cond_formula],
            stopIfTrue=True,
            fill=_ERR_FILL,
            font=_ERR_FONT,
        ),
    )


def _populate_hidden_lists_sheet(
    wb: Any, mm_start_row: int, mm_end_row: int
) -> None:
    """Create/refresh hidden _Lists sheet powering cross-sheet dynamic dropdowns."""
    if "_Lists" in wb.sheetnames:
        del wb["_Lists"]
    ws_l = wb.create_sheet("_Lists")
    ws_l.sheet_state = "hidden"

    # Col A: Dynamic Mode_Scope choices (ALL + Chip_Mode entries from 1_Overview)
    ws_l.cell(1, 1, "Mode_Scope")
    ws_l.cell(2, 1, "ALL")
    for idx, ov_row in enumerate(range(mm_start_row, mm_end_row + 1), 3):
        ws_l.cell(
            idx,
            1,
            f"=IF('1_Overview'!A{ov_row}=\"\",\"\",'1_Overview'!A{ov_row})",
        )

    # Col B: Built-in CDC templates & INST subtypes
    ws_l.cell(1, 2, "CDC_Templates_And_Subtypes")
    for idx, item in enumerate(_BUILTIN_CDC_CHOICES, 2):
        ws_l.cell(idx, 2, item)

    # Col C: Built-in IO templates
    ws_l.cell(1, 3, "IO_Templates")
    for idx, item in enumerate(_BUILTIN_IO_TEMPLATES, 2):
        ws_l.cell(idx, 3, item)

    # Col D: Macro clocks from 3_Macro_Clocks (for Ref_Clock & Exception objects)
    ws_l.cell(1, 4, "Macro_Clocks")
    for r in range(2, _DATA_END_ROW + 1):
        ws_l.cell(
            r,
            4,
            f"=IF('3_Macro_Clocks'!A{r}=\"\",\"\",'3_Macro_Clocks'!A{r})",
        )

    # Col E: ANY + Macro clocks (for 6_CDC Src_Clk / Dst_Clk)
    ws_l.cell(1, 5, "CDC_Clocks")
    ws_l.cell(2, 5, "ANY")
    for r in range(2, _DATA_END_ROW + 1):
        ws_l.cell(
            r + 1,
            5,
            f"=IF('3_Macro_Clocks'!A{r}=\"\",\"\",'3_Macro_Clocks'!A{r})",
        )

    # Col F: ASYNC + Macro clocks (for 4_Links Peer_Clk_or_Pattern)
    ws_l.cell(1, 6, "Link_Peer_Clocks")
    ws_l.cell(2, 6, "ASYNC")
    for r in range(2, _DATA_END_ROW + 1):
        ws_l.cell(
            r + 1,
            6,
            f"=IF('3_Macro_Clocks'!A{r}=\"\",\"\",'3_Macro_Clocks'!A{r})",
        )

    # Col G: dom:<Domain> entries derived from 3_Macro_Clocks!G (for 8_Clock_Groups)
    ws_l.cell(1, 7, "Domain_Groups")
    for r in range(2, _DATA_END_ROW + 1):
        ws_l.cell(
            r,
            7,
            f"=IF('3_Macro_Clocks'!G{r}=\"\",\"\",\"dom:\"&'3_Macro_Clocks'!G{r})",
        )


def _write_overview_legend(ws1: Any) -> None:
    """Place a compact visual color legend in G1:H5 (outside parsed A:E columns)."""
    ws1.cell(1, 7, "Cell Color Legend").fill = _LEG_HDR_FILL
    ws1.cell(1, 7).font = _HDR_FONT
    ws1.cell(1, 7).alignment = Alignment(horizontal="center", vertical="center")
    ws1.cell(1, 8, "Interactive Linkage Meaning").fill = _LEG_HDR_FILL
    ws1.cell(1, 8).font = _HDR_FONT
    ws1.cell(1, 8).alignment = Alignment(horizontal="center", vertical="center")
    ws1.column_dimensions["G"].width = 20
    ws1.column_dimensions["H"].width = 48

    legend_rows = [
        (
            "N/A (Auto-Masked)",
            "Not applicable for current row selection — leave blank",
            _MASK_FILL,
            _MASK_FONT,
        ),
        (
            "Conflict / Invalid",
            "Value entered in masked field or invalid option combo — clear/fix",
            _ERR_FILL,
            _ERR_FONT,
        ),
        (
            "Required (Missing)",
            "Mandatory field for selected type — fill before lint/build",
            _REQ_FILL,
            _REQ_FONT,
        ),
        (
            "Dynamic Dropdown",
            "Mode_Scope / Inst_ID / CRG_Inst auto-link across sheets",
            _SEC_FILL,
            _SEC_FONT,
        ),
    ]
    for idx, (lbl, desc, fill, font) in enumerate(legend_rows, 2):
        c_lbl = ws1.cell(idx, 7, lbl)
        c_lbl.fill = fill
        c_lbl.font = font
        c_lbl.border = _CELL_BORDER
        c_lbl.alignment = Alignment(horizontal="center", vertical="center")
        c_desc = ws1.cell(idx, 8, desc)
        c_desc.font = _DESC_FONT
        c_desc.border = _CELL_BORDER
        c_desc.alignment = Alignment(vertical="center")


def _apply_data_grid_borders(
    ws: Any, start_row: int, end_row: int, max_col: int
) -> None:
    """Apply light borders to populated data rows so spreadsheets stay crisp."""
    for r in range(start_row, end_row + 1):
        for c in range(1, max_col + 1):
            cell = ws.cell(r, c)
            cell.border = _CELL_BORDER
            cell.alignment = Alignment(vertical="center")


def _apply_workbook_linkages(
    wb: Any, scope_u: str, kv_row_map: dict[str, int], mm_hdr_row: int
) -> None:
    """Attach cross-sheet dropdowns, auto-masking, required & conflict rules."""
    mm_start = mm_hdr_row + 1
    mm_end = mm_hdr_row + _MODE_ROWS
    _populate_hidden_lists_sheet(wb, mm_start, mm_end)
    mode_scope_ref = f"=_Lists!$A$2:$A${2 + _MODE_ROWS}"
    cdc_tpl_ref = f"=_Lists!$B$2:$B${1 + len(_BUILTIN_CDC_CHOICES)}"
    io_tpl_ref = f"=_Lists!$C$2:$C${1 + len(_BUILTIN_IO_TEMPLATES)}"
    macro_clk_ref = f"=_Lists!$D$2:$D${_DATA_END_ROW}"
    cdc_clk_ref = f"=_Lists!$E$2:$E${_DATA_END_ROW + 1}"
    link_peer_ref = f"=_Lists!$F$2:$F${_DATA_END_ROW + 1}"
    dom_grp_ref = f"=_Lists!$G$2:$G${_DATA_END_ROW}"
    inst_id_ref = f"='2_Instances'!$A$2:$A${_DATA_END_ROW}"

    # ------------------------------------------------------------------
    # Sheet 1: 1_Overview
    # ------------------------------------------------------------------
    ws1 = wb["1_Overview"]
    r_scope = kv_row_map["scope"]
    r_cuts = kv_row_map["cuts_file"]
    r_no_se = kv_row_map["dft_no_scan_en"]
    r_pmx_map = kv_row_map["dft_pinmux_mode_map"]
    r_emit_bc = kv_row_map["dft_emit_basic_clks"]
    r_sc_port = kv_row_map["scan_clk_port"]
    r_sc_per = kv_row_map["scan_clk_period_ns"]
    r_ats = kv_row_map["atspeed_use_func_clks"]
    r_strip = kv_row_map["strip_internal_anchors"]

    _add_dv(ws1, "B", ["CHIP_TOP", "SUBSYS"], r_scope, r_scope)
    _add_dv(ws1, "B", ["TRUE", "FALSE"], r_no_se, r_no_se)
    _add_dv(ws1, "B", ["TRUE", "FALSE"], r_emit_bc, r_emit_bc)
    _add_dv(ws1, "B", ["TRUE", "FALSE"], r_ats, r_ats)
    _add_dv(ws1, "B", ["TRUE", "FALSE"], r_strip, r_strip)
    _add_dv(
        ws1,
        "B",
        _CRG_MODE_PRESETS,
        mm_start,
        mm_end,
        strict=False,
        prompt_title="CRG Mode",
        prompt="Pick preset or type CRG manifest mode name.",
    )
    _add_dv(
        ws1,
        "C",
        ["FUNC_BASE"],
        mm_start,
        mm_end,
        strict=False,
        prompt_title="Pinmux Scenario",
        prompt="Pick FUNC_BASE or type Pinmux scenario key (CHIP_TOP).",
    )
    _add_dv(ws1, "D", ["TRUE", "FALSE"], mm_start, mm_end)

    # Mask CHIP_TOP-only KV settings when scope == SUBSYS (gray mask, keep defaults)
    subsys_cond = f'UPPER($B${r_scope})="SUBSYS"'
    _add_mask_rules(ws1, "B", "B", r_cuts, r_cuts, subsys_cond, error_on_filled=False)
    _add_mask_rules(
        ws1, "B", "B", r_pmx_map, r_pmx_map, subsys_cond, error_on_filled=False
    )

    # Mask DFT basic clock settings when dft_emit_basic_clks != TRUE
    no_basic_clks = f'UPPER($B${r_emit_bc})<>"TRUE"'
    _add_mask_rules(
        ws1, "B", "B", r_sc_port, r_ats, no_basic_clks, error_on_filled=False
    )
    _add_required_rule(
        ws1, "B", r_sc_port, r_sc_port, f'UPPER($B${r_emit_bc})="TRUE"'
    )
    _add_invalid_rule(
        ws1,
        "B",
        r_sc_per,
        r_sc_per,
        f'AND(UPPER($B${r_emit_bc})="TRUE",ISNUMBER($B${r_sc_per}),$B${r_sc_per}<=0)',
    )

    # MODE_MATRIX: duplicate mode guard, dim inactive rows, mask Pinmux_Scenario for SUBSYS
    _add_invalid_rule(
        ws1,
        "A",
        mm_start,
        mm_end,
        f'AND($A{mm_start}<>"",COUNTIF($A${mm_start}:$A${mm_end},$A{mm_start})>1)',
    )
    _add_mask_rules(
        ws1,
        "A",
        "E",
        mm_start,
        mm_end,
        f'AND($A{mm_start}<>"",UPPER($D{mm_start})="FALSE")',
        error_on_filled=False,
    )
    _add_mask_rules(
        ws1,
        "C",
        "C",
        mm_start,
        mm_end,
        f'AND($A{mm_start}<>"",{subsys_cond})',
        error_on_filled=True,
    )
    _add_required_rule(
        ws1,
        "B",
        mm_start,
        mm_end,
        f'AND($A{mm_start}<>"",UPPER($D{mm_start})<>"FALSE")',
    )
    _add_required_rule(
        ws1,
        "C",
        mm_start,
        mm_end,
        f'AND($A{mm_start}<>"",UPPER($D{mm_start})<>"FALSE",UPPER($B${r_scope})="CHIP_TOP")',
    )
    _write_overview_legend(ws1)

    # ------------------------------------------------------------------
    # Sheet 2: 2_Instances
    # A:Inst_ID B:Type C:Hier_Path D:Parent_Inst E:Manifest_or_File
    # F:Integration_Mode G:Hier_Var_Name H:Default_Cut I:Notes
    # ------------------------------------------------------------------
    ws2 = wb["2_Instances"]
    _add_dv(
        ws2,
        "B",
        ["CRG", "PINMUX", "SUBSYS", "HARD_MACRO", "RAW_IP", "EXT_DFT_SDC"],
        prompt_title="Instance Role",
        prompt="Select role; inapplicable columns auto-mask.",
    )
    _add_dv(
        ws2,
        "D",
        f"=$A$2:$A${_DATA_END_ROW}",
        strict=False,
        prompt_title="Parent SUBSYS",
        prompt="Pick parent SUBSYS Inst_ID (leave blank if under current top).",
    )
    _add_dv(
        ws2,
        "F",
        ["MANIFEST", "HIER_VAR", "DIRECT"],
        prompt_title="Integration Mode",
        prompt="CRG/PINMUX/SUBSYS=MANIFEST; RAW_IP=HIER_VAR or DIRECT.",
    )
    _add_dv(
        ws2,
        "H",
        ["rtl", "ilm", "etm"],
        prompt_title="Default Cut (SUBSYS)",
        prompt="Only applies to SUBSYS instances (default: rtl).",
    )
    ws2.auto_filter.ref = f"A1:I{_DATA_END_ROW}"

    # Duplicate Inst_ID & self-parent guards
    _add_invalid_rule(
        ws2, "A", 2, _DATA_END_ROW, f'AND($A2<>"",COUNTIF($A$2:$A${_DATA_END_ROW},$A2)>1)'
    )
    _add_invalid_rule(ws2, "D", 2, _DATA_END_ROW, 'AND($A2<>"",$D2<>"",$D2=$A2)')

    # Auto-masking rules on 2_Instances
    _add_mask_rules(ws2, "C", "C", 2, _DATA_END_ROW, 'UPPER($B2)="EXT_DFT_SDC"')
    _add_mask_rules(
        ws2,
        "D",
        "D",
        2,
        _DATA_END_ROW,
        'OR(UPPER($B2)="CRG",UPPER($B2)="PINMUX",UPPER($B2)="EXT_DFT_SDC")',
    )
    _add_mask_rules(ws2, "E", "E", 2, _DATA_END_ROW, 'UPPER($B2)="HARD_MACRO"')
    _add_mask_rules(
        ws2,
        "F",
        "F",
        2,
        _DATA_END_ROW,
        'OR(UPPER($B2)="HARD_MACRO",UPPER($B2)="EXT_DFT_SDC")',
    )
    _add_mask_rules(
        ws2,
        "G",
        "G",
        2,
        _DATA_END_ROW,
        'AND($B2<>"",NOT(AND(UPPER($B2)="RAW_IP",UPPER($F2)="HIER_VAR")))',
    )
    _add_mask_rules(
        ws2,
        "H",
        "H",
        2,
        _DATA_END_ROW,
        'AND($B2<>"",UPPER($B2)<>"SUBSYS")',
    )
    # Invalid Integration_Mode combo alerts
    _add_invalid_rule(
        ws2,
        "F",
        2,
        _DATA_END_ROW,
        'OR(AND(OR(UPPER($B2)="CRG",UPPER($B2)="PINMUX",UPPER($B2)="SUBSYS"),$F2<>"",UPPER($F2)<>"MANIFEST"),AND(UPPER($B2)="RAW_IP",UPPER($F2)="MANIFEST"))',
    )
    # Required highlights
    _add_required_rule(ws2, "B", 2, _DATA_END_ROW, '$A2<>""')
    _add_required_rule(
        ws2,
        "C",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",OR(UPPER($B2)="SUBSYS",UPPER($B2)="HARD_MACRO",UPPER($B2)="RAW_IP"))',
    )
    _add_required_rule(
        ws2,
        "E",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",$B2<>"",UPPER($B2)<>"HARD_MACRO")',
    )
    _add_required_rule(
        ws2,
        "F",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",OR(UPPER($B2)="CRG",UPPER($B2)="PINMUX",UPPER($B2)="SUBSYS",UPPER($B2)="RAW_IP"))',
    )
    _add_required_rule(
        ws2,
        "G",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",UPPER($B2)="RAW_IP",UPPER($F2)="HIER_VAR")',
    )

    # ------------------------------------------------------------------
    # Sheet 3: 3_Macro_Clocks
    # A:Clk_Name B:Inst_ID C:Target_Type D:Rel_Pin_or_Port E:Period_ns
    # F:Duty_Pct G:Domain H:Mode_Scope I:Cut_Scope J:Notes
    # ------------------------------------------------------------------
    ws3 = wb["3_Macro_Clocks"]
    _add_dv(
        ws3,
        "B",
        inst_id_ref,
        strict=False,
        prompt_title="Source Instance",
        prompt="Required for PIN target; linked to 2_Instances!Inst_ID.",
    )
    _add_dv(
        ws3,
        "C",
        ["PIN", "PORT", "VIRTUAL"],
        prompt_title="Clock Target Type",
        prompt="PORT masks Inst_ID; VIRTUAL masks Inst_ID & Rel_Pin_or_Port.",
    )
    _add_dv(
        ws3,
        "F",
        _DUTY_PRESETS,
        strict=False,
        prompt_title="Duty Cycle (%)",
        prompt="Pick preset (default 50) or enter any value in (0, 100).",
    )
    _add_dv(
        ws3,
        "G",
        f"=$G$2:$G${_DATA_END_ROW}",
        strict=False,
        prompt_title="Clock Domain",
        prompt="Reuse an existing domain or type a new domain name.",
    )
    _add_dv(
        ws3,
        "H",
        mode_scope_ref,
        strict=False,
        prompt_title="Mode Scope",
        prompt="Pick ALL/mode or type comma-separated modes (e.g. NOM,TURBO).",
    )
    _add_dv(ws3, "I", ["ALL", "ETM_ONLY"])
    ws3.auto_filter.ref = f"A1:J{_DATA_END_ROW}"

    _add_mask_rules(
        ws3,
        "B",
        "B",
        2,
        _DATA_END_ROW,
        'OR(UPPER($C2)="PORT",UPPER($C2)="VIRTUAL")',
    )
    _add_mask_rules(ws3, "D", "D", 2, _DATA_END_ROW, 'UPPER($C2)="VIRTUAL"')
    _add_invalid_rule(
        ws3, "E", 2, _DATA_END_ROW, 'AND($E2<>"",ISNUMBER($E2),$E2<=0)'
    )
    _add_invalid_rule(
        ws3,
        "F",
        2,
        _DATA_END_ROW,
        'AND($F2<>"",ISNUMBER($F2),OR($F2<=0,$F2>=100))',
    )
    _add_required_rule(ws3, "B", 2, _DATA_END_ROW, 'AND($A2<>"",UPPER($C2)="PIN")')
    _add_required_rule(ws3, "C", 2, _DATA_END_ROW, '$A2<>""')
    _add_required_rule(
        ws3,
        "D",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",OR(UPPER($C2)="PIN",UPPER($C2)="PORT"))',
    )
    _add_required_rule(ws3, "E", 2, _DATA_END_ROW, '$A2<>""')
    _add_required_rule(ws3, "G", 2, _DATA_END_ROW, '$A2<>""')
    _add_required_rule(ws3, "H", 2, _DATA_END_ROW, '$A2<>""')

    # ------------------------------------------------------------------
    # Sheet 4: 4_Links
    # A:Link_ID B:Kind C:Mode_Scope D:View_Scope E:CRG_Inst
    # F:CRG_Signal G:Peer_Clk_or_Pattern H:Owner I:Reason
    # ------------------------------------------------------------------
    ws4 = wb["4_Links"]
    _add_dv(ws4, "B", ["CLKEN", "EXT_HW_REQ"])
    _add_dv(
        ws4,
        "C",
        mode_scope_ref,
        strict=False,
        prompt_title="Mode Scope",
        prompt="Pick ALL/mode or enter comma-separated modes.",
    )
    _add_dv(ws4, "D", ["INTERNAL", "INTERFACE"])
    _add_dv(
        ws4,
        "E",
        inst_id_ref,
        strict=False,
        prompt_title="CRG Instance",
        prompt="Linked to 2_Instances!Inst_ID (pick CRG container).",
    )
    _add_dv(
        ws4,
        "G",
        link_peer_ref,
        strict=False,
        prompt_title="Peer Clock / Reg Pattern",
        prompt="EXT_HW_REQ: pick ASYNC/clock; CLKEN: type register wildcard (u_apb/*).",
    )
    ws4.auto_filter.ref = f"A1:I{_DATA_END_ROW}"
    _add_invalid_rule(
        ws4, "A", 2, _DATA_END_ROW, f'AND($A2<>"",COUNTIF($A$2:$A${_DATA_END_ROW},$A2)>1)'
    )
    for req_col in ("B", "C", "D", "E", "F", "G", "H", "I"):
        _add_required_rule(ws4, req_col, 2, _DATA_END_ROW, '$A2<>""')

    # ------------------------------------------------------------------
    # Sheet 5: 5_IO_Timing
    # ------------------------------------------------------------------
    ws5 = wb["5_IO_Timing"]
    _add_invalid_rule(
        ws5, "A", 2, _DATA_END_ROW, f'AND($A2<>"",COUNTIF($A$2:$A${_DATA_END_ROW},$A2)>1)'
    )
    if scope_u == "SUBSYS":
        # A:Rule_ID B:Direction C:Ports_or_ALL_OTHER D:Ref_Clock E:Is_Virtual
        # F:Input_Max G:Input_Min H:Output_Max I:Output_Min J:Mode_Scope K:Notes
        _add_dv(
            ws5,
            "B",
            ["IN", "OUT", "INOUT"],
            prompt_title="Port Direction",
            prompt="IN masks Output_*; OUT masks Input_*; INOUT enables all.",
        )
        _add_dv(
            ws5,
            "C",
            ["ALL_OTHER"],
            strict=False,
            prompt_title="Ports / ALL_OTHER",
            prompt="Pick ALL_OTHER or enter port pattern / list.",
        )
        _add_dv(
            ws5,
            "D",
            macro_clk_ref,
            strict=False,
            prompt_title="Reference Clock",
            prompt="Pick declared clock or type CRG/virtual clock name.",
        )
        _add_dv(ws5, "E", ["TRUE", "FALSE"])
        for dcol in ("F", "G", "H", "I"):
            _add_dv(
                ws5,
                dcol,
                _PCT_DELAY_PRESETS,
                strict=False,
                prompt_title="Delay Budget",
                prompt="Pick % of Ref_Clock period or type absolute ns.",
            )
        _add_dv(
            ws5,
            "J",
            mode_scope_ref,
            strict=False,
            prompt_title="Mode Scope",
            prompt="Pick ALL/mode or enter comma-separated modes.",
        )
        ws5.auto_filter.ref = f"A1:K{_DATA_END_ROW}"

        _add_mask_rules(ws5, "F", "G", 2, _DATA_END_ROW, 'UPPER($B2)="OUT"')
        _add_mask_rules(ws5, "H", "I", 2, _DATA_END_ROW, 'UPPER($B2)="IN"')

        for req_col in ("B", "C", "D", "J"):
            _add_required_rule(ws5, req_col, 2, _DATA_END_ROW, '$A2<>""')
        for req_col in ("F", "G"):
            _add_required_rule(
                ws5,
                req_col,
                2,
                _DATA_END_ROW,
                'AND($A2<>"",OR(UPPER($B2)="IN",UPPER($B2)="INOUT"))',
            )
        for req_col in ("H", "I"):
            _add_required_rule(
                ws5,
                req_col,
                2,
                _DATA_END_ROW,
                'AND($A2<>"",OR(UPPER($B2)="OUT",UPPER($B2)="INOUT"))',
            )
    else:
        # A:If_ID B:Signal_or_Pad C:Direction D:Mode_Scope E:Timing_Type
        # F:Ref_Clock G:Use_Vclk H:Max_Delay_ns I:Min_Delay_ns
        # J:Derived_Clk_Signal K:Template_Name L:Template_Params M:Notes
        _add_dv(ws5, "C", ["IN", "OUT", "INOUT"])
        _add_dv(
            ws5,
            "D",
            mode_scope_ref,
            strict=False,
            prompt_title="Mode Scope",
            prompt="Pick ALL/mode or enter comma-separated modes.",
        )
        _add_dv(
            ws5,
            "E",
            ["ASYNC", "SYS_SYNC", "TEMPLATE"],
            prompt_title="Timing Type",
            prompt="ASYNC masks F:L; SYS_SYNC masks K:L; TEMPLATE masks H:I.",
        )
        _add_dv(
            ws5,
            "F",
            macro_clk_ref,
            strict=False,
            prompt_title="Reference Clock",
            prompt="Pick declared clock or type CRG clock name.",
        )
        _add_dv(ws5, "G", ["TRUE", "FALSE"])
        _add_dv(
            ws5,
            "K",
            io_tpl_ref,
            strict=False,
            prompt_title="IO Template",
            prompt="Pick built-in template or type custom .sdc path.",
        )
        ws5.auto_filter.ref = f"A1:M{_DATA_END_ROW}"

        # ASYNC masks F:L (allow harmless FALSE in Use_Vclk without red alert)
        _add_mask_rules(ws5, "F", "F", 2, _DATA_END_ROW, 'UPPER($E2)="ASYNC"')
        _add_mask_rules(
            ws5,
            "G",
            "G",
            2,
            _DATA_END_ROW,
            'UPPER($E2)="ASYNC"',
            nonempty_expr='UPPER(G2)="TRUE"',
        )
        _add_mask_rules(ws5, "H", "L", 2, _DATA_END_ROW, 'UPPER($E2)="ASYNC"')
        # SYS_SYNC masks Template_Name & Template_Params (K:L)
        _add_mask_rules(ws5, "K", "L", 2, _DATA_END_ROW, 'UPPER($E2)="SYS_SYNC"')
        # TEMPLATE masks Max/Min_Delay_ns (H:I)
        _add_mask_rules(ws5, "H", "I", 2, _DATA_END_ROW, 'UPPER($E2)="TEMPLATE"')

        for req_col in ("B", "C", "D", "E"):
            _add_required_rule(ws5, req_col, 2, _DATA_END_ROW, '$A2<>""')
        _add_required_rule(
            ws5,
            "F",
            2,
            _DATA_END_ROW,
            'AND($A2<>"",OR(UPPER($E2)="SYS_SYNC",UPPER($E2)="TEMPLATE"))',
        )
        for req_col in ("H", "I"):
            _add_required_rule(
                ws5,
                req_col,
                2,
                _DATA_END_ROW,
                'AND($A2<>"",UPPER($E2)="SYS_SYNC")',
            )
        _add_required_rule(
            ws5, "K", 2, _DATA_END_ROW, 'AND($A2<>"",UPPER($E2)="TEMPLATE")'
        )

    # ------------------------------------------------------------------
    # Sheet 6: 6_CDC
    # A:Rule_ID B:Type C:Mode_Scope D:View_Scope E:Src_Clk F:Dst_Clk
    # G:Ref_or_Template_or_File H:Target_Pattern I:Stages J:Margin
    # K:Bus_Factor L:Owner M:Reason
    # ------------------------------------------------------------------
    ws6 = wb["6_CDC"]
    _add_dv(
        ws6,
        "B",
        ["GLOBAL", "BRIDGE", "INST", "INCLUDE"],
        prompt_title="CDC Rule Type",
        prompt="INCLUDE/GLOBAL/INST(QUASI_STATIC/GRAY_PTR) auto-mask N/A cols.",
    )
    _add_dv(
        ws6,
        "C",
        mode_scope_ref,
        strict=False,
        prompt_title="Mode Scope",
        prompt="Pick ALL/mode or enter comma-separated modes.",
    )
    _add_dv(ws6, "D", ["INTERNAL", "INTERFACE"])
    _add_dv(
        ws6,
        "E",
        cdc_clk_ref,
        strict=False,
        prompt_title="Source Clock",
        prompt="Pick ANY/clock or type CRG clock name.",
    )
    _add_dv(
        ws6,
        "F",
        cdc_clk_ref,
        strict=False,
        prompt_title="Destination Clock",
        prompt="Pick ANY/clock or type CRG clock name.",
    )
    _add_dv(
        ws6,
        "G",
        cdc_tpl_ref,
        strict=False,
        prompt_title="Ref / Template / Subtype",
        prompt="GLOBAL: *SYNC2FF*; BRIDGE: template; INST: GRAY_PTR/DMUX_DATA/QUASI_STATIC; INCLUDE: yaml.",
    )
    _add_dv(
        ws6,
        "I",
        _STAGE_PRESETS,
        strict=False,
        prompt_title="Sync Stages",
        prompt="Pick 2/3/4 or enter integer stage count.",
    )
    _add_dv(
        ws6,
        "J",
        _MARGIN_PRESETS,
        strict=False,
        prompt_title="Sync Margin",
        prompt="Pick margin factor (default inherits 1_Overview.cdc_sync_margin).",
    )
    ws6.auto_filter.ref = f"A1:M{_DATA_END_ROW}"
    _add_invalid_rule(
        ws6, "A", 2, _DATA_END_ROW, f'AND($A2<>"",COUNTIF($A$2:$A${_DATA_END_ROW},$A2)>1)'
    )

    # INCLUDE masks C:F and H:M
    _add_mask_rules(ws6, "C", "F", 2, _DATA_END_ROW, 'UPPER($B2)="INCLUDE"')
    _add_mask_rules(ws6, "H", "M", 2, _DATA_END_ROW, 'UPPER($B2)="INCLUDE"')
    # GLOBAL masks Src_Clk (allowing ANY), Target_Pattern, Stages (gray-only), Bus_Factor
    _add_mask_rules(
        ws6,
        "E",
        "E",
        2,
        _DATA_END_ROW,
        'UPPER($B2)="GLOBAL"',
        nonempty_expr='AND(E2<>"",UPPER(E2)<>"ANY")',
    )
    _add_mask_rules(ws6, "H", "H", 2, _DATA_END_ROW, 'UPPER($B2)="GLOBAL"')
    _add_mask_rules(
        ws6, "I", "I", 2, _DATA_END_ROW, 'UPPER($B2)="GLOBAL"', error_on_filled=False
    )
    _add_mask_rules(ws6, "K", "K", 2, _DATA_END_ROW, 'UPPER($B2)="GLOBAL"')
    # INST + QUASI_STATIC masks Src_Clk (allowing ANY), Stages, Margin, Bus_Factor
    qs_cond = 'AND(UPPER($B2)="INST",UPPER($G2)="QUASI_STATIC")'
    _add_mask_rules(
        ws6,
        "E",
        "E",
        2,
        _DATA_END_ROW,
        qs_cond,
        nonempty_expr='AND(E2<>"",UPPER(E2)<>"ANY")',
    )
    _add_mask_rules(ws6, "I", "K", 2, _DATA_END_ROW, qs_cond)
    # INST + GRAY_PTR masks Bus_Factor (uses T_MIN only)
    _add_mask_rules(
        ws6,
        "K",
        "K",
        2,
        _DATA_END_ROW,
        'AND(UPPER($B2)="INST",UPPER($G2)="GRAY_PTR")',
    )

    # Required highlights on 6_CDC
    for req_col in ("B", "G"):
        _add_required_rule(ws6, req_col, 2, _DATA_END_ROW, '$A2<>""')
    for req_col in ("C", "D", "L", "M"):
        _add_required_rule(
            ws6, req_col, 2, _DATA_END_ROW, 'AND($A2<>"",UPPER($B2)<>"INCLUDE")'
        )
    _add_required_rule(
        ws6,
        "E",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",OR(UPPER($B2)="BRIDGE",AND(UPPER($B2)="INST",UPPER($G2)<>"QUASI_STATIC")))',
    )
    for req_col in ("F", "H"):
        _add_required_rule(
            ws6,
            req_col,
            2,
            _DATA_END_ROW,
            'AND($A2<>"",OR(UPPER($B2)="BRIDGE",UPPER($B2)="INST"))',
        )

    # ------------------------------------------------------------------
    # Sheet 7: 7_Exceptions
    # A:Ex_ID B:Type C:Mode_Scope D:Stage_Scope E:View_Scope
    # F:From G:Through H:To I:Value_or_SDC J:Owner K:Reason
    # ------------------------------------------------------------------
    ws7 = wb["7_Exceptions"]
    _add_dv(
        ws7,
        "B",
        ["FP", "MCP", "CASE", "RAW_SDC", "FILE"],
        prompt_title="Exception Type",
        prompt="FILE masks C:H & J:K; RAW_SDC masks F:H; CASE masks F:G.",
    )
    _add_dv(
        ws7,
        "C",
        mode_scope_ref,
        strict=False,
        prompt_title="Mode Scope",
        prompt="Pick ALL/mode or enter comma-separated modes.",
    )
    _add_dv(ws7, "D", ["ALL", "PRE_CTS", "POST_CTS"])
    _add_dv(ws7, "E", ["INTERNAL", "INTERFACE"])
    for ocol in ("F", "G", "H"):
        _add_dv(
            ws7,
            ocol,
            macro_clk_ref,
            strict=False,
            prompt_title="Clock / Object",
            prompt="Pick clock or type clk:/port:/cell:/pin:/top_pin:/[get_*].",
        )
    _add_dv(
        ws7,
        "I",
        _EX_VALUE_PRESETS,
        strict=False,
        prompt_title="Value / Raw SDC / File",
        prompt="FP: -hold/-setup | MCP: N or S:H | CASE: 0/1 | RAW_SDC/FILE: text/path.",
    )
    ws7.auto_filter.ref = f"A1:K{_DATA_END_ROW}"
    _add_invalid_rule(
        ws7, "A", 2, _DATA_END_ROW, f'AND($A2<>"",COUNTIF($A$2:$A${_DATA_END_ROW},$A2)>1)'
    )

    _add_mask_rules(ws7, "C", "H", 2, _DATA_END_ROW, 'UPPER($B2)="FILE"')
    _add_mask_rules(ws7, "J", "K", 2, _DATA_END_ROW, 'UPPER($B2)="FILE"')
    _add_mask_rules(ws7, "F", "H", 2, _DATA_END_ROW, 'UPPER($B2)="RAW_SDC"')
    _add_mask_rules(ws7, "F", "G", 2, _DATA_END_ROW, 'UPPER($B2)="CASE"')

    # Invalid value alerts on Value_or_SDC
    _add_invalid_rule(
        ws7,
        "I",
        2,
        _DATA_END_ROW,
        'AND(UPPER($B2)="CASE",$I2<>"",$I2<>0,$I2<>1,$I2<>"0",$I2<>"1")',
    )
    _add_invalid_rule(
        ws7,
        "I",
        2,
        _DATA_END_ROW,
        'AND(UPPER($B2)="FP",$I2<>"",LOWER($I2)<>"-hold",LOWER($I2)<>"-setup")',
    )
    # Required highlights on 7_Exceptions
    _add_required_rule(ws7, "B", 2, _DATA_END_ROW, '$A2<>""')
    for req_col in ("C", "D", "E", "J", "K"):
        _add_required_rule(
            ws7, req_col, 2, _DATA_END_ROW, 'AND($A2<>"",UPPER($B2)<>"FILE")'
        )
    _add_required_rule(
        ws7, "H", 2, _DATA_END_ROW, 'AND($A2<>"",UPPER($B2)="CASE")'
    )
    _add_required_rule(
        ws7,
        "I",
        2,
        _DATA_END_ROW,
        'AND($A2<>"",OR(UPPER($B2)="MCP",UPPER($B2)="CASE",UPPER($B2)="RAW_SDC",UPPER($B2)="FILE"))',
    )

    # ------------------------------------------------------------------
    # Sheet 8: 8_Clock_Groups
    # A:Rule_ID B:Relation C:Mode_Scope D:Group_A E:Group_B F:Notes
    # ------------------------------------------------------------------
    ws8 = wb["8_Clock_Groups"]
    _add_dv(ws8, "B", ["SYNC_MERGE", "ASYNC", "PHYS_EXCL", "LOG_EXCL"])
    _add_dv(
        ws8,
        "C",
        mode_scope_ref,
        strict=False,
        prompt_title="Mode Scope",
        prompt="Pick ALL/mode or enter comma-separated modes.",
    )
    for gcol in ("D", "E"):
        _add_dv(
            ws8,
            gcol,
            dom_grp_ref,
            strict=False,
            prompt_title="Domain or Clocks",
            prompt="Pick dom:<domain> or type CRG domain / comma-separated clocks.",
        )
    ws8.auto_filter.ref = f"A1:F{_DATA_END_ROW}"
    _add_invalid_rule(
        ws8, "A", 2, _DATA_END_ROW, f'AND($A2<>"",COUNTIF($A$2:$A${_DATA_END_ROW},$A2)>1)'
    )
    for req_col in ("B", "C", "D", "E"):
        _add_required_rule(ws8, req_col, 2, _DATA_END_ROW, '$A2<>""')


def _build_base_workbook(scope_u: str) -> tuple[Any, dict[str, int], int]:
    """Build the styled 8-sheet workbook skeleton without populating spec rows."""
    wb = openpyxl.Workbook()

    # Sheet 1: 1_Overview
    ws1 = wb.active
    ws1.title = "1_Overview"
    _style_header(
        ws1,
        1,
        ["Key", "Value", "Description"],
        widths={1: 26, 2: 46, 3: 52},
    )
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
            "Optional external cuts.yaml path (CHIP_TOP only)",
        ),
        ("dft_no_scan_en", "FALSE", "TRUE strips # @dft_scan_en case lines"),
        (
            "dft_pinmux_mode_map",
            ",".join(f"{k}:{v}" for k, v in DEFAULT_DFT_PINMUX_MAP.items()),
            "CRG DFT mode -> Pinmux dft_modes mapping (CHIP_TOP only)",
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
    kv_row_map: dict[str, int] = {}
    for r_idx, (k, v, desc) in enumerate(kv_rows, 2):
        kv_row_map[k] = r_idx
        c_k = ws1.cell(row=r_idx, column=1, value=k)
        c_k.font = _KEY_FONT
        c_k.border = _CELL_BORDER
        c_v = ws1.cell(row=r_idx, column=2, value=v)
        c_v.border = _CELL_BORDER
        c_d = ws1.cell(row=r_idx, column=3, value=desc)
        c_d.font = _DESC_FONT
        c_d.border = _CELL_BORDER

    sec_row = len(kv_rows) + 3
    for col_i in range(1, 6):
        sc = ws1.cell(row=sec_row, column=col_i)
        sc.fill = _SEC_FILL
        sc.font = _SEC_FONT
    ws1.cell(row=sec_row, column=1, value="# SECTION: MODE_MATRIX")

    mm_hdr_row = sec_row + 1
    _style_header(
        ws1,
        mm_hdr_row,
        ["Chip_Mode", "CRG_Mode", "Pinmux_Scenario", "Active", "Description"],
        widths={1: 26, 2: 24, 3: 24, 4: 12, 5: 38},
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
        widths={1: 18, 2: 16, 3: 28, 4: 18, 5: 38, 6: 18, 7: 18, 8: 14, 9: 28},
        comments={
            2: "CRG/PINMUX/SUBSYS -> MANIFEST; HARD_MACRO -> no manifest; RAW_IP -> HIER_VAR or DIRECT; EXT_DFT_SDC -> mode:path.",
            4: "Optional parent SUBSYS Inst_ID for arbitrary nesting. Leave blank for top-level instances.",
            7: "Only used when Type=RAW_IP and Integration_Mode=HIER_VAR (replaces ${VAR}).",
            8: "Only used when Type=SUBSYS (rtl | ilm | etm).",
        },
    )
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
        widths={1: 20, 2: 18, 3: 14, 4: 22, 5: 13, 6: 12, 7: 20, 8: 16, 9: 14, 10: 26},
        comments={
            3: "PIN: Inst_ID + Rel_Pin; PORT: top port (Inst_ID masked); VIRTUAL: virtual clock (Inst_ID & Rel_Pin masked).",
            9: "ETM_ONLY: emits only when associated SUBSYS is pruned to ETM (resolves SOC-L13).",
        },
    )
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
        widths={1: 22, 2: 15, 3: 15, 4: 14, 5: 18, 6: 24, 7: 28, 8: 14, 9: 32},
        comments={
            7: "CLKEN: consumer register wildcard (e.g. u_apb/*); EXT_HW_REQ: external launch clock name or ASYNC.",
        },
    )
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
            widths={
                1: 18,
                2: 13,
                3: 24,
                4: 20,
                5: 12,
                6: 13,
                7: 13,
                8: 13,
                9: 13,
                10: 15,
                11: 26,
            },
            comments={
                2: "IN masks Output_Max/Min; OUT masks Input_Max/Min; INOUT uses all four.",
                3: "Port pattern/list or ALL_OTHER (auto-excludes clocks, async resets, and explicit overrides).",
                6: "Supports percentage of Ref_Clock period (e.g. 60%) or absolute ns (e.g. 2.5).",
            },
        )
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
            widths={
                1: 18,
                2: 20,
                3: 13,
                4: 15,
                5: 14,
                6: 18,
                7: 12,
                8: 14,
                9: 14,
                10: 20,
                11: 18,
                12: 28,
                13: 24,
            },
            comments={
                2: "Pinmux logical signal name (recommended) or direct physical Pad name; separate multiple with ',' or ';'.",
                5: "ASYNC masks F:L; SYS_SYNC masks Template cols (K:L); TEMPLATE masks Max/Min_Delay_ns (H:I).",
                12: "Key=Value pairs separated by ';' (e.g. tco_max=2.5;tco_min=0.5;clk_sig=SPI0_SCLK).",
            },
        )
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
        widths={
            1: 20,
            2: 12,
            3: 15,
            4: 14,
            5: 18,
            6: 18,
            7: 26,
            8: 26,
            9: 10,
            10: 10,
            11: 12,
            12: 14,
            13: 30,
        },
        comments={
            2: "GLOBAL: lib ref_name; BRIDGE: CDC template; INST: GRAY_PTR/DMUX_DATA/QUASI_STATIC; INCLUDE: external cdc_rules.yaml.",
            7: "Fill *SYNC2FF* (GLOBAL), template name (BRIDGE), subtype (INST), or YAML path (INCLUDE).",
        },
    )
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
        widths={
            1: 18,
            2: 12,
            3: 15,
            4: 14,
            5: 14,
            6: 26,
            7: 22,
            8: 26,
            9: 28,
            10: 14,
            11: 30,
        },
        comments={
            6: "Use explicit prefix: clk:, port:, cell:, pin:, top_pin:, top_cell:, or raw [get_* ...].",
            9: "FP: blank/-hold/-setup | MCP: N or S:H | CASE: 0 or 1 | RAW_SDC: 1-line SDC | FILE: path to .sdc.",
        },
    )
    ws7.freeze_panes = "A2"

    # Sheet 8: 8_Clock_Groups
    ws8 = wb.create_sheet("8_Clock_Groups")
    _style_header(
        ws8,
        1,
        ["Rule_ID", "Relation", "Mode_Scope", "Group_A", "Group_B", "Notes"],
        widths={1: 18, 2: 15, 3: 15, 4: 26, 5: 26, 6: 30},
        comments={
            4: "Domain name (dom:<domain>) or comma-separated clock names.",
        },
    )
    ws8.freeze_panes = "A2"

    return wb, kv_row_map, mm_hdr_row


def write_template_excel(path: Path, scope: str = "CHIP_TOP") -> Path:
    """Create a styled 8-sheet soc_sdc v2.0 Excel template with full interactive linkages."""
    scope_u = scope.strip().upper()
    if scope_u not in ("CHIP_TOP", "SUBSYS"):
        raise ValueError(f"Unsupported scope '{scope}' (expected CHIP_TOP or SUBSYS)")

    wb, kv_row_map, mm_hdr_row = _build_base_workbook(scope_u)

    ws1 = wb["1_Overview"]
    ws1.cell(row=mm_hdr_row + 1, column=1, value="DEFAULT")
    ws1.cell(row=mm_hdr_row + 1, column=2, value="default")
    ws1.cell(
        row=mm_hdr_row + 1, column=3, value="FUNC_BASE" if scope_u == "CHIP_TOP" else ""
    )
    ws1.cell(row=mm_hdr_row + 1, column=4, value="TRUE")
    ws1.cell(row=mm_hdr_row + 1, column=5, value="Default functional mode")
    _apply_data_grid_borders(ws1, mm_hdr_row + 1, mm_hdr_row + 1, 5)

    _apply_workbook_linkages(wb, scope_u, kv_row_map, mm_hdr_row)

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
    if scope_u not in ("CHIP_TOP", "SUBSYS"):
        raise ValueError(f"Unsupported scope '{scope_u}' (expected CHIP_TOP or SUBSYS)")

    wb, kv_row_map, mm_hdr_row = _build_base_workbook(scope_u)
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
    for k, val in kv_updates.items():
        if k in kv_row_map:
            ws1.cell(kv_row_map[k], 2, val)

    for m_idx, mr in enumerate(spec.modes, 1):
        r = mm_hdr_row + m_idx
        ws1.cell(r, 1, mr.chip_mode)
        ws1.cell(r, 2, mr.crg_mode)
        ws1.cell(r, 3, mr.pinmux_scenario if scope_u == "CHIP_TOP" else "")
        ws1.cell(r, 4, _bool_cell(mr.active))
        ws1.cell(r, 5, mr.description)
    if spec.modes:
        _apply_data_grid_borders(ws1, mm_hdr_row + 1, mm_hdr_row + len(spec.modes), 5)

    # Sheet 2: 2_Instances (keep N/A cells blank to align with auto-mask rules)
    ws2 = wb["2_Instances"]
    for inst in spec.instances:
        itype = inst.inst_type.upper()
        imode = inst.integration_mode.upper()
        ws2.append(
            [
                inst.inst_id,
                itype,
                "" if itype == "EXT_DFT_SDC" else inst.hier_path,
                "" if itype in ("CRG", "PINMUX", "EXT_DFT_SDC") else inst.parent_inst,
                "" if itype == "HARD_MACRO" else inst.manifest_or_file,
                "" if itype in ("HARD_MACRO", "EXT_DFT_SDC") else imode,
                inst.hier_var_name if (itype == "RAW_IP" and imode == "HIER_VAR") else "",
                inst.default_cut if itype == "SUBSYS" else "",
                inst.notes,
            ]
        )
    if spec.instances:
        _apply_data_grid_borders(ws2, 2, 1 + len(spec.instances), 9)

    # Sheet 3: 3_Macro_Clocks
    ws3 = wb["3_Macro_Clocks"]
    for mc in spec.macro_clocks:
        ttype = mc.target_type.upper()
        ws3.append(
            [
                mc.clk_name,
                mc.inst_id if ttype == "PIN" else "",
                ttype,
                "" if ttype == "VIRTUAL" else mc.rel_pin_or_port,
                mc.period_ns,
                mc.duty_pct,
                mc.domain,
                mc.mode_scope,
                mc.cut_scope,
                mc.notes,
            ]
        )
    if spec.macro_clocks:
        _apply_data_grid_borders(ws3, 2, 1 + len(spec.macro_clocks), 10)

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
    if spec.links:
        _apply_data_grid_borders(ws4, 2, 1 + len(spec.links), 9)

    # Sheet 5: 5_IO_Timing
    ws5 = wb["5_IO_Timing"]
    if scope_u == "SUBSYS":
        for bb in spec.boundary_budgets:
            bdir = bb.direction.upper()
            ws5.append(
                [
                    bb.rule_id,
                    bdir,
                    bb.ports_or_all_other,
                    bb.ref_clock,
                    _bool_cell(bb.is_virtual),
                    "" if bdir == "OUT" else bb.input_max,
                    "" if bdir == "OUT" else bb.input_min,
                    "" if bdir == "IN" else bb.output_max,
                    "" if bdir == "IN" else bb.output_min,
                    bb.mode_scope,
                    bb.notes,
                ]
            )
        if spec.boundary_budgets:
            _apply_data_grid_borders(ws5, 2, 1 + len(spec.boundary_budgets), 11)
    else:
        for pi in spec.pad_interfaces:
            tt = pi.timing_type.upper()
            if tt == "ASYNC":
                ws5.append(
                    [
                        pi.if_id,
                        pi.signal_or_pad,
                        pi.direction,
                        pi.mode_scope,
                        tt,
                        "",
                        "",
                        None,
                        None,
                        "",
                        "",
                        "",
                        pi.notes,
                    ]
                )
            else:
                ws5.append(
                    [
                        pi.if_id,
                        pi.signal_or_pad,
                        pi.direction,
                        pi.mode_scope,
                        tt,
                        pi.ref_clock,
                        _bool_cell(pi.use_vclk),
                        None if tt == "TEMPLATE" else pi.max_delay_ns,
                        None if tt == "TEMPLATE" else pi.min_delay_ns,
                        pi.derived_clk_signal,
                        "" if tt == "SYS_SYNC" else pi.template_name,
                        "" if tt == "SYS_SYNC" else pi.template_params,
                        pi.notes,
                    ]
                )
        if spec.pad_interfaces:
            _apply_data_grid_borders(ws5, 2, 1 + len(spec.pad_interfaces), 13)

    # Sheet 6: 6_CDC
    ws6 = wb["6_CDC"]
    for rule in spec.cdc_rules:
        rt = rule.rule_type.upper()
        sub = rule.ref_or_template_or_file.upper()
        if rt == "INCLUDE":
            ws6.append(
                [
                    rule.rule_id,
                    rt,
                    "",
                    "",
                    "",
                    "",
                    rule.ref_or_template_or_file,
                    "",
                    None,
                    None,
                    None,
                    "",
                    "",
                ]
            )
        elif rt == "GLOBAL":
            ws6.append(
                [
                    rule.rule_id,
                    rt,
                    rule.mode_scope,
                    rule.view_scope,
                    "",
                    rule.dst_clk,
                    rule.ref_or_template_or_file,
                    "",
                    None,
                    rule.margin,
                    None,
                    rule.owner,
                    rule.reason,
                ]
            )
        elif rt == "INST" and sub == "QUASI_STATIC":
            ws6.append(
                [
                    rule.rule_id,
                    rt,
                    rule.mode_scope,
                    rule.view_scope,
                    "",
                    rule.dst_clk,
                    rule.ref_or_template_or_file,
                    rule.target_pattern,
                    None,
                    None,
                    None,
                    rule.owner,
                    rule.reason,
                ]
            )
        else:
            ws6.append(
                [
                    rule.rule_id,
                    rt,
                    rule.mode_scope,
                    rule.view_scope,
                    rule.src_clk,
                    rule.dst_clk,
                    rule.ref_or_template_or_file,
                    rule.target_pattern,
                    rule.stages,
                    rule.margin,
                    None if (rt == "INST" and sub == "GRAY_PTR") else rule.bus_factor,
                    rule.owner,
                    rule.reason,
                ]
            )
    if spec.cdc_rules:
        _apply_data_grid_borders(ws6, 2, 1 + len(spec.cdc_rules), 13)

    # Sheet 7: 7_Exceptions
    ws7 = wb["7_Exceptions"]
    for ex in spec.exceptions:
        et = ex.ex_type.upper()
        if et == "FILE":
            ws7.append(
                [
                    ex.ex_id,
                    et,
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    ex.value_or_sdc,
                    "",
                    "",
                ]
            )
        else:
            ws7.append(
                [
                    ex.ex_id,
                    et,
                    ex.mode_scope,
                    ex.stage_scope,
                    ex.view_scope,
                    "" if et in ("RAW_SDC", "CASE") else ex.from_obj,
                    "" if et in ("RAW_SDC", "CASE") else ex.through_obj,
                    "" if et == "RAW_SDC" else ex.to_obj,
                    ex.value_or_sdc,
                    ex.owner,
                    ex.reason,
                ]
            )
    if spec.exceptions:
        _apply_data_grid_borders(ws7, 2, 1 + len(spec.exceptions), 11)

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
    if spec.clock_groups:
        _apply_data_grid_borders(ws8, 2, 1 + len(spec.clock_groups), 6)

    _apply_workbook_linkages(wb, scope_u, kv_row_map, mm_hdr_row)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path
