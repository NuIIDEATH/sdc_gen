"""Parsers for Git-managed text rules: cuts.yaml, cdc_rules.yaml, exceptions/*.sdc."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .model import (
    VALID_CUT_VIEWS,
    CdcRuleSpec,
    CutProfile,
    ExceptionSpec,
    norm_hier,
)


def parse_cuts_yaml(path: Path | None) -> list[CutProfile]:
    """Load Cut Profiles from cuts.yaml and always ensure built-in all_rtl & all_etm exist."""
    profiles: dict[str, CutProfile] = {
        "all_rtl": CutProfile(
            name="all_rtl", default_view="rtl", overrides={}, force_default=True
        ),
        "all_etm": CutProfile(
            name="all_etm", default_view="etm", overrides={}, force_default=True
        ),
    }
    if path is None or not path.is_file():
        return list(profiles.values())

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cuts_map = raw.get("cuts")
    if not isinstance(cuts_map, dict):
        return list(profiles.values())

    for cname, body in cuts_map.items():
        if not isinstance(body, dict):
            continue
        has_explicit = "default" in body
        default_view = str(body.get("default", "rtl")).strip().lower()
        if default_view not in VALID_CUT_VIEWS:
            raise ValueError(
                f"{path}: cut '{cname}' invalid default view '{default_view}'"
            )
        overrides: dict[str, str] = {}
        for k, v in body.items():
            if k == "default":
                continue
            vv = str(v).strip().lower()
            if vv not in VALID_CUT_VIEWS:
                raise ValueError(
                    f"{path}: cut '{cname}' target '{k}' invalid view '{vv}'"
                )
            overrides[norm_hier(str(k)) or str(k).strip()] = vv
        force = cname in ("all_rtl", "all_etm") and not overrides
        profiles[str(cname)] = CutProfile(
            name=str(cname),
            default_view=default_view,
            overrides=overrides,
            force_default=force,
            has_explicit_default=has_explicit,
        )
    return list(profiles.values())


def _opt_float(val: Any) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    return float(val)


def _opt_int(val: Any, default: int = 2) -> int:
    if val is None or str(val).strip() == "":
        return default
    return int(val)


def parse_cdc_rules_yaml(
    path: Path,
    *,
    origin: str = "top",
    subsys_hier: str = "",
) -> list[CdcRuleSpec]:
    """Parse external cdc_rules.yaml into CdcRuleSpec list."""
    if not path.is_file():
        raise FileNotFoundError(f"CDC rules file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_rules = data.get("rules") if isinstance(data, dict) else data
    if not isinstance(raw_rules, list):
        raise TypeError(f"{path}: expected 'rules' list in cdc_rules.yaml")

    out: list[CdcRuleSpec] = []
    for idx, item in enumerate(raw_rules, 1):
        if not isinstance(item, dict):
            continue
        rtype = str(item.get("type", "BRIDGE")).strip().upper()
        ref_val = (
            item.get("ref_or_template_or_file")
            or item.get("template")
            or item.get("ref_name")
            or item.get("subtype")
            or ""
        )
        out.append(
            CdcRuleSpec(
                rule_id=str(item.get("rule_id") or f"CDC_YAML_{idx}"),
                rule_type=rtype,
                mode_scope=str(item.get("mode_scope") or "ALL").strip(),
                view_scope=str(item.get("view_scope") or "INTERNAL").strip().upper(),
                src_clk=str(item.get("src_clk") or "ANY").strip(),
                dst_clk=str(item.get("dst_clk") or "ANY").strip(),
                ref_or_template_or_file=str(ref_val).strip(),
                target_pattern=str(item.get("target_pattern") or "").strip(),
                stages=_opt_int(item.get("stages"), 2),
                margin=_opt_float(item.get("margin")),
                bus_factor=_opt_float(item.get("bus_factor")),
                owner=str(item.get("owner") or "").strip(),
                reason=str(item.get("reason") or "").strip(),
                origin=origin,
                subsys_hier=subsys_hier,
            )
        )
    return out


def parse_exceptions_sdc(
    path: Path,
    *,
    origin: str = "top",
    subsys_hier: str = "",
) -> tuple[list[ExceptionSpec], list[str]]:
    """Parse external exceptions/*.sdc with # @id/@mode/@stage/@view/@owner/@reason metadata headers.

    Returns (parsed_exceptions, raw_lines) so Linter SOC-L14 can inspect raw lines.
    """
    if not path.is_file():
        raise FileNotFoundError(f"Exceptions SDC file not found: {path}")
    raw_text = path.read_text(encoding="utf-8")
    raw_lines = raw_text.splitlines()

    specs: list[ExceptionSpec] = []
    meta: dict[str, str] = {}
    stmts: list[str] = []
    auto_idx = 0

    def _flush() -> None:
        nonlocal auto_idx, meta, stmts
        if not stmts:
            return
        auto_idx += 1
        ex_id = meta.get("id") or f"{path.stem}_{auto_idx:02d}"
        mode_scope = meta.get("mode") or "ALL"
        stage_scope = (meta.get("stage") or "ALL").upper()
        view_scope = (meta.get("view") or "INTERNAL").upper()
        owner = meta.get("owner") or ""
        reason = meta.get("reason") or ""
        for s_idx, stmt in enumerate(stmts, 1):
            cur_id = ex_id if len(stmts) == 1 else f"{ex_id}_{s_idx}"
            specs.append(
                ExceptionSpec(
                    ex_id=cur_id,
                    ex_type="RAW_SDC",
                    mode_scope=mode_scope,
                    stage_scope=stage_scope,
                    view_scope=view_scope,
                    value_or_sdc=stmt,
                    owner=owner,
                    reason=reason,
                    origin=origin,
                    subsys_hier=subsys_hier,
                    source_file=str(path),
                )
            )
        meta = {}
        stmts = []

    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]
        stripped = line.strip()
        if not stripped:
            if stmts:
                _flush()
            i += 1
            continue
        if stripped.startswith("#"):
            # Metadata tag line
            after = stripped[1:].strip()
            if after.startswith("@"):
                parts = after.split(None, 1)
                tag = parts[0][1:].lower()
                val = parts[1].strip() if len(parts) > 1 else ""
                if tag == "id" and stmts:
                    _flush()
                meta[tag] = val
            i += 1
            continue

        # Join backslash-continued Tcl lines
        buf = stripped
        while buf.endswith("\\") and i + 1 < len(raw_lines):
            i += 1
            buf = buf[:-1].rstrip() + " " + raw_lines[i].strip()
        stmts.append(buf)
        i += 1

    _flush()
    return specs, raw_lines


def write_scaffold_files(spec_path: Path, scope: str) -> list[Path]:
    """Create companion cuts.yaml, cdc_rules.yaml, and exceptions/README_example.sdc next to spec.xlsx."""
    base = spec_path.parent
    base.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    if scope.upper() == "CHIP_TOP":
        cuts_p = base / "cuts.yaml"
        if not cuts_p.exists():
            cuts_p.write_text(
                "cuts:\n"
                "  all_rtl:\n"
                "    default: rtl\n"
                "  all_etm:\n"
                "    default: etm\n"
                "  tapeout_mix:\n"
                "    default: rtl\n"
                "    # u_npu_sub: etm\n"
                "    # u_cpu_sub: rtl\n"
                "    # u_cpu_sub/u_cluster0/u_core0: etm\n",
                encoding="utf-8",
            )
            written.append(cuts_p)

    cdc_p = base / "cdc_rules.yaml"
    if not cdc_p.exists():
        cdc_p.write_text(
            "rules: []\n"
            "# Example:\n"
            "#  - rule_id: CDC_AXI_BRIDGE_01\n"
            "#    type: BRIDGE\n"
            "#    mode_scope: ALL\n"
            "#    view_scope: INTERFACE\n"
            "#    src_clk: clk_axi_fab\n"
            "#    dst_clk: npu_clk_npu_bus\n"
            "#    template: axi_async_bridge\n"
            "#    target_pattern: u_axi_async_bridge\n"
            "#    stages: 2\n"
            "#    margin: 0.8\n"
            "#    owner: owner_name\n"
            "#    reason: AXI4 async bridge between sys fabric and subsystem\n",
            encoding="utf-8",
        )
        written.append(cdc_p)

    ex_dir = base / "exceptions"
    ex_dir.mkdir(parents=True, exist_ok=True)
    ex_p = ex_dir / "README_example.sdc"
    if not ex_p.exists():
        ex_p.write_text(
            "# Example external exception file (use ${_hier} for relative hierarchy prefix)\n"
            "# @id EX_EXAMPLE_01\n"
            "# @mode ALL\n"
            "# @stage ALL\n"
            "# @view INTERNAL\n"
            "# @owner owner_name\n"
            "# @reason Static CSR config written only while engine is halted\n"
            '# set_false_path -from [get_cells -quiet "${_hier}u_cfg_reg/static_mode_q_reg*"]\n',
            encoding="utf-8",
        )
        written.append(ex_p)

    return written
