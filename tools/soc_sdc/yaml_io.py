"""LLM-friendly YAML intermediate spec format (Schema v2.0), unified loader, and YAML <-> Excel converters."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

from .excel_io import parse_excel, write_excel_from_spec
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

YAML_SPEC_SUFFIXES = (".yaml", ".yml")
EXCEL_SPEC_SUFFIXES = (".xlsx", ".xlsm")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _str_val(val: Any, default: str = "") -> str:
    if val is None:
        return default
    return str(val).strip()


def _bool_val(val: Any, default: bool = False) -> bool:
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
    raise ValueError(f"Invalid boolean value in YAML spec: {val!r}")


def _float_opt(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    s = str(val).strip()
    if s == "":
        return None
    return float(s)


def _int_val(val: Any, default: int) -> int:
    if val is None:
        return default
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    s = str(val).strip()
    if s == "":
        return default
    return int(float(s))


def _first_key(d: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Return the first present (non-None) value among alias keys without clobbering 0 / False."""
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _parse_dft_pinmux_map(raw: Any) -> dict[str, str]:
    out = dict(DEFAULT_DFT_PINMUX_MAP)
    if raw is None:
        return out
    if isinstance(raw, dict):
        for k, v in raw.items():
            ks, vs = str(k).strip(), str(v).strip()
            if ks and vs:
                out[ks] = vs
        return out
    if isinstance(raw, str):
        for item in raw.split(","):
            tok = item.strip()
            if not tok or ":" not in tok:
                continue
            k, v = tok.split(":", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
        return out
    raise TypeError(f"Invalid dft_pinmux_mode_map type: {type(raw).__name__}")


def parse_yaml_spec(path: Path, *, expand_includes: bool = True) -> SocSdcSpec:
    """Parse an LLM-friendly soc_sdc v2.0 YAML spec into SocSdcSpec."""
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"YAML spec not found: {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{path}: YAML spec root must be a mapping")

    ov_raw = raw.get("overview")
    if not isinstance(ov_raw, dict):
        raise TypeError(f"{path}: missing required 'overview' mapping")

    scope = _str_val(ov_raw.get("scope"), "CHIP_TOP").upper()
    if scope not in ("CHIP_TOP", "SUBSYS"):
        raise ValueError(f"{path}: invalid overview.scope '{scope}'")

    chip_name = _str_val(ov_raw.get("chip_name")) or path.stem
    cdc_default_max = _float_opt(ov_raw.get("cdc_default_max_delay"))
    cdc_sync_margin = _float_opt(ov_raw.get("cdc_sync_margin"))
    scan_clk_period = _float_opt(ov_raw.get("scan_clk_period_ns"))

    overview = OverviewConfig(
        chip_name=chip_name,
        scope=scope,
        top_module=_str_val(ov_raw.get("top_module")) or f"{chip_name}_top",
        cdc_default_max_delay=20.0 if cdc_default_max is None else cdc_default_max,
        cdc_sync_margin=0.8 if cdc_sync_margin is None else cdc_sync_margin,
        cuts_file=_str_val(ov_raw.get("cuts_file")),
        dft_no_scan_en=_bool_val(ov_raw.get("dft_no_scan_en"), False),
        dft_pinmux_mode_map=_parse_dft_pinmux_map(ov_raw.get("dft_pinmux_mode_map")),
        dft_emit_basic_clks=_bool_val(ov_raw.get("dft_emit_basic_clks"), False),
        scan_clk_port=_str_val(ov_raw.get("scan_clk_port")),
        scan_clk_period_ns=20.0 if scan_clk_period is None else scan_clk_period,
        atspeed_use_func_clks=_bool_val(ov_raw.get("atspeed_use_func_clks"), True),
        strip_internal_anchors=_bool_val(ov_raw.get("strip_internal_anchors"), True),
    )

    modes: list[ModeRow] = []
    for item in raw.get("modes") or []:
        if not isinstance(item, dict):
            continue
        modes.append(
            ModeRow(
                chip_mode=_str_val(_first_key(item, "chip_mode", "mode", "name")),
                crg_mode=_str_val(item.get("crg_mode"), "default") or "default",
                pinmux_scenario=_str_val(item.get("pinmux_scenario")),
                active=_bool_val(item.get("active"), True),
                description=_str_val(item.get("description")),
            )
        )

    instances: list[InstanceSpec] = []
    for item in raw.get("instances") or []:
        if not isinstance(item, dict):
            continue
        instances.append(
            InstanceSpec(
                inst_id=_str_val(item.get("inst_id")),
                inst_type=_str_val(_first_key(item, "type", "inst_type")).upper(),
                hier_path=_str_val(item.get("hier_path")),
                parent_inst=_str_val(item.get("parent_inst")),
                manifest_or_file=_str_val(
                    _first_key(item, "manifest_or_file", "manifest", "file")
                ),
                integration_mode=_str_val(item.get("integration_mode")).upper(),
                hier_var_name=_str_val(item.get("hier_var_name")),
                default_cut=_str_val(item.get("default_cut"), "rtl").lower() or "rtl",
                notes=_str_val(item.get("notes")),
            )
        )

    macro_clocks: list[MacroClockSpec] = []
    for item in raw.get("macro_clocks") or []:
        if not isinstance(item, dict):
            continue
        clk_n = _str_val(item.get("clk_name"))
        per_v = _float_opt(item.get("period_ns"))
        duty_v = _float_opt(item.get("duty_pct"))
        period_ns = 10.0 if per_v is None else per_v
        if period_ns <= 0.0:
            raise ValueError(
                f"{path}: macro_clocks '{clk_n}' period_ns must be > 0 (got {period_ns})"
            )
        macro_clocks.append(
            MacroClockSpec(
                clk_name=clk_n,
                inst_id=_str_val(item.get("inst_id")),
                target_type=_str_val(item.get("target_type"), "PIN").upper() or "PIN",
                rel_pin_or_port=_str_val(item.get("rel_pin_or_port")),
                period_ns=period_ns,
                duty_pct=50.0 if duty_v is None else duty_v,
                domain=_str_val(item.get("domain")),
                mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                cut_scope=_str_val(item.get("cut_scope"), "ALL").upper() or "ALL",
                notes=_str_val(item.get("notes")),
            )
        )

    links: list[LinkSpec] = []
    for item in raw.get("links") or []:
        if not isinstance(item, dict):
            continue
        links.append(
            LinkSpec(
                link_id=_str_val(item.get("link_id")),
                kind=_str_val(item.get("kind")).upper(),
                mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                view_scope=_str_val(item.get("view_scope"), "INTERNAL").upper()
                or "INTERNAL",
                crg_inst=_str_val(item.get("crg_inst")),
                crg_signal=_str_val(item.get("crg_signal")),
                peer_clk_or_pattern=_str_val(
                    _first_key(
                        item, "peer_clk_or_pattern", "peer_pattern", "peer", "peer_clk"
                    )
                ),
                owner=_str_val(item.get("owner")),
                reason=_str_val(item.get("reason")),
            )
        )

    boundary_budgets: list[BoundaryBudgetSpec] = []
    pad_interfaces: list[PadInterfaceSpec] = []
    if scope == "SUBSYS":
        for item in raw.get("boundary_budgets") or []:
            if not isinstance(item, dict):
                continue
            boundary_budgets.append(
                BoundaryBudgetSpec(
                    rule_id=_str_val(item.get("rule_id")),
                    direction=_str_val(item.get("direction"), "IN").upper() or "IN",
                    ports_or_all_other=_str_val(
                        _first_key(item, "ports_or_all_other", "ports")
                    ),
                    ref_clock=_str_val(item.get("ref_clock")),
                    is_virtual=_bool_val(item.get("is_virtual"), False),
                    input_max=_str_val(item.get("input_max")),
                    input_min=_str_val(item.get("input_min")),
                    output_max=_str_val(item.get("output_max")),
                    output_min=_str_val(item.get("output_min")),
                    mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                    notes=_str_val(item.get("notes")),
                )
            )
    else:
        for item in raw.get("pad_interfaces") or []:
            if not isinstance(item, dict):
                continue
            pad_interfaces.append(
                PadInterfaceSpec(
                    if_id=_str_val(item.get("if_id")),
                    signal_or_pad=_str_val(
                        _first_key(item, "signal_or_pad", "signal", "pad")
                    ),
                    direction=_str_val(item.get("direction"), "IN").upper() or "IN",
                    mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                    timing_type=_str_val(item.get("timing_type"), "SYS_SYNC").upper()
                    or "SYS_SYNC",
                    ref_clock=_str_val(item.get("ref_clock")),
                    use_vclk=_bool_val(item.get("use_vclk"), False),
                    max_delay_ns=_float_opt(item.get("max_delay_ns")),
                    min_delay_ns=_float_opt(item.get("min_delay_ns")),
                    derived_clk_signal=_str_val(item.get("derived_clk_signal")),
                    template_name=_str_val(item.get("template_name")),
                    template_params=_str_val(item.get("template_params")),
                    notes=_str_val(item.get("notes")),
                )
            )

    included_files: list[str] = []
    cdc_rules: list[CdcRuleSpec] = []
    for item in raw.get("cdc_rules") or []:
        if not isinstance(item, dict):
            continue
        rtype = _str_val(_first_key(item, "type", "rule_type"), "BRIDGE").upper()
        ref_val = _str_val(
            _first_key(
                item,
                "ref_or_template_or_file",
                "template",
                "ref_name",
                "subtype",
                "file",
                "ref",
            )
        )
        if rtype == "INCLUDE" and expand_includes:
            inc_path = (path.parent / ref_val).resolve()
            included_files.append(str(inc_path))
            cdc_rules.extend(
                parse_cdc_rules_yaml(inc_path, origin="top", subsys_hier="")
            )
            continue
        cdc_rules.append(
            CdcRuleSpec(
                rule_id=_str_val(item.get("rule_id")),
                rule_type=rtype,
                mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                view_scope=_str_val(item.get("view_scope"), "INTERNAL").upper()
                or "INTERNAL",
                src_clk=_str_val(
                    item.get("src_clk"), "" if rtype == "INCLUDE" else "ANY"
                ),
                dst_clk=_str_val(
                    item.get("dst_clk"), "" if rtype == "INCLUDE" else "ANY"
                ),
                ref_or_template_or_file=ref_val,
                target_pattern=_str_val(item.get("target_pattern")),
                stages=_int_val(item.get("stages"), 2),
                margin=_float_opt(item.get("margin")),
                bus_factor=_float_opt(item.get("bus_factor")),
                owner=_str_val(item.get("owner")),
                reason=_str_val(item.get("reason")),
            )
        )

    exceptions: list[ExceptionSpec] = []
    for item in raw.get("exceptions") or []:
        if not isinstance(item, dict):
            continue
        ex_type = _str_val(_first_key(item, "type", "ex_type"), "FP").upper()
        val_or_sdc = _str_val(_first_key(item, "value_or_sdc", "value", "sdc", "file"))
        if ex_type == "FILE" and expand_includes:
            ex_path = (path.parent / val_or_sdc).resolve()
            included_files.append(str(ex_path))
            parsed_exs, _raw = parse_exceptions_sdc(
                ex_path, origin="top", subsys_hier=""
            )
            exceptions.extend(parsed_exs)
            continue
        exceptions.append(
            ExceptionSpec(
                ex_id=_str_val(item.get("ex_id")),
                ex_type=ex_type,
                mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                stage_scope=_str_val(item.get("stage_scope"), "ALL").upper() or "ALL",
                view_scope=_str_val(item.get("view_scope"), "INTERNAL").upper()
                or "INTERNAL",
                from_obj=_str_val(_first_key(item, "from", "from_obj")),
                through_obj=_str_val(_first_key(item, "through", "through_obj")),
                to_obj=_str_val(_first_key(item, "to", "to_obj")),
                value_or_sdc=val_or_sdc,
                owner=_str_val(item.get("owner")),
                reason=_str_val(item.get("reason")),
            )
        )

    clock_groups: list[ClockGroupRuleSpec] = []
    for item in raw.get("clock_groups") or []:
        if not isinstance(item, dict):
            continue
        clock_groups.append(
            ClockGroupRuleSpec(
                rule_id=_str_val(item.get("rule_id")),
                relation=_str_val(item.get("relation"), "ASYNC").upper() or "ASYNC",
                mode_scope=_str_val(item.get("mode_scope"), "ALL") or "ALL",
                group_a=_str_val(item.get("group_a")),
                group_b=_str_val(item.get("group_b")),
                notes=_str_val(item.get("notes")),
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


def spec_to_yaml_dict(spec: SocSdcSpec) -> dict[str, Any]:
    """Serialize SocSdcSpec into a canonical, lossless YAML-ready dictionary."""
    ov = spec.overview
    scope_u = ov.scope.strip().upper()
    data: dict[str, Any] = {
        "schema_version": "2.0",
        "overview": {
            "chip_name": ov.chip_name,
            "scope": scope_u,
            "top_module": ov.top_module,
            "cdc_default_max_delay": ov.cdc_default_max_delay,
            "cdc_sync_margin": ov.cdc_sync_margin,
            "cuts_file": ov.cuts_file,
            "dft_no_scan_en": ov.dft_no_scan_en,
            "dft_pinmux_mode_map": dict(ov.dft_pinmux_mode_map),
            "dft_emit_basic_clks": ov.dft_emit_basic_clks,
            "scan_clk_port": ov.scan_clk_port,
            "scan_clk_period_ns": ov.scan_clk_period_ns,
            "atspeed_use_func_clks": ov.atspeed_use_func_clks,
            "strip_internal_anchors": ov.strip_internal_anchors,
        },
        "modes": [
            {
                "chip_mode": mr.chip_mode,
                "crg_mode": mr.crg_mode,
                "pinmux_scenario": mr.pinmux_scenario,
                "active": mr.active,
                "description": mr.description,
            }
            for mr in spec.modes
        ],
        "instances": [
            {
                "inst_id": inst.inst_id,
                "type": inst.inst_type,
                "hier_path": inst.hier_path,
                "parent_inst": inst.parent_inst,
                "manifest_or_file": inst.manifest_or_file,
                "integration_mode": inst.integration_mode,
                "hier_var_name": inst.hier_var_name,
                "default_cut": inst.default_cut,
                "notes": inst.notes,
            }
            for inst in spec.instances
        ],
        "macro_clocks": [
            {
                "clk_name": mc.clk_name,
                "inst_id": mc.inst_id,
                "target_type": mc.target_type,
                "rel_pin_or_port": mc.rel_pin_or_port,
                "period_ns": mc.period_ns,
                "duty_pct": mc.duty_pct,
                "domain": mc.domain,
                "mode_scope": mc.mode_scope,
                "cut_scope": mc.cut_scope,
                "notes": mc.notes,
            }
            for mc in spec.macro_clocks
        ],
        "links": [
            {
                "link_id": lk.link_id,
                "kind": lk.kind,
                "mode_scope": lk.mode_scope,
                "view_scope": lk.view_scope,
                "crg_inst": lk.crg_inst,
                "crg_signal": lk.crg_signal,
                "peer_clk_or_pattern": lk.peer_clk_or_pattern,
                "owner": lk.owner,
                "reason": lk.reason,
            }
            for lk in spec.links
        ],
    }

    if scope_u == "SUBSYS":
        data["boundary_budgets"] = [
            {
                "rule_id": bb.rule_id,
                "direction": bb.direction,
                "ports_or_all_other": bb.ports_or_all_other,
                "ref_clock": bb.ref_clock,
                "is_virtual": bb.is_virtual,
                "input_max": bb.input_max,
                "input_min": bb.input_min,
                "output_max": bb.output_max,
                "output_min": bb.output_min,
                "mode_scope": bb.mode_scope,
                "notes": bb.notes,
            }
            for bb in spec.boundary_budgets
        ]
    else:
        data["pad_interfaces"] = [
            {
                "if_id": pi.if_id,
                "signal_or_pad": pi.signal_or_pad,
                "direction": pi.direction,
                "mode_scope": pi.mode_scope,
                "timing_type": pi.timing_type,
                "ref_clock": pi.ref_clock,
                "use_vclk": pi.use_vclk,
                "max_delay_ns": pi.max_delay_ns,
                "min_delay_ns": pi.min_delay_ns,
                "derived_clk_signal": pi.derived_clk_signal,
                "template_name": pi.template_name,
                "template_params": pi.template_params,
                "notes": pi.notes,
            }
            for pi in spec.pad_interfaces
        ]

    data["cdc_rules"] = [
        {
            "rule_id": r.rule_id,
            "type": r.rule_type,
            "mode_scope": r.mode_scope,
            "view_scope": r.view_scope,
            "src_clk": r.src_clk,
            "dst_clk": r.dst_clk,
            "ref_or_template_or_file": r.ref_or_template_or_file,
            "target_pattern": r.target_pattern,
            "stages": r.stages,
            "margin": r.margin,
            "bus_factor": r.bus_factor,
            "owner": r.owner,
            "reason": r.reason,
        }
        for r in spec.cdc_rules
    ]
    data["exceptions"] = [
        {
            "ex_id": ex.ex_id,
            "type": ex.ex_type,
            "mode_scope": ex.mode_scope,
            "stage_scope": ex.stage_scope,
            "view_scope": ex.view_scope,
            "from": ex.from_obj,
            "through": ex.through_obj,
            "to": ex.to_obj,
            "value_or_sdc": ex.value_or_sdc,
            "owner": ex.owner,
            "reason": ex.reason,
        }
        for ex in spec.exceptions
    ]
    data["clock_groups"] = [
        {
            "rule_id": cg.rule_id,
            "relation": cg.relation,
            "mode_scope": cg.mode_scope,
            "group_a": cg.group_a,
            "group_b": cg.group_b,
            "notes": cg.notes,
        }
        for cg in spec.clock_groups
    ]
    return data


def write_yaml_spec(spec: SocSdcSpec, path: Path) -> Path:
    """Write a canonical soc_sdc v2.0 YAML spec file."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# soc_sdc v2.0 YAML Specification (Schema 2.0)\n"
        "# Compatible with: soc_sdc build / lint / yaml2xlsx / diff\n"
    )
    body = yaml.safe_dump(
        spec_to_yaml_dict(spec),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    out_path.write_text(header + body, encoding="utf-8")
    return out_path


def write_template_yaml(path: Path, scope: str = "CHIP_TOP") -> Path:
    """Create a starter LLM-friendly soc_sdc v2.0 YAML template."""
    scope_u = scope.strip().upper()
    if scope_u not in ("CHIP_TOP", "SUBSYS"):
        raise ValueError(f"Unsupported scope '{scope}' (expected CHIP_TOP or SUBSYS)")

    spec = SocSdcSpec(
        overview=OverviewConfig(
            chip_name="demo_soc" if scope_u == "CHIP_TOP" else "demo_subsys",
            scope=scope_u,
            top_module="demo_soc_top" if scope_u == "CHIP_TOP" else "demo_subsys_top",
            cuts_file="cuts.yaml" if scope_u == "CHIP_TOP" else "",
            scan_clk_port="scan_clk",
        ),
        modes=[
            ModeRow(
                chip_mode="DEFAULT",
                crg_mode="default",
                pinmux_scenario="FUNC_BASE" if scope_u == "CHIP_TOP" else "",
                active=True,
                description="Default functional mode",
            )
        ],
    )
    return write_yaml_spec(spec, path)


def load_spec(path: Path, *, expand_includes: bool = True) -> SocSdcSpec:
    """Load a soc_sdc specification from either .xlsx or .yaml/.yml."""
    p = Path(path)
    suf = p.suffix.lower()
    if suf in YAML_SPEC_SUFFIXES:
        return parse_yaml_spec(p, expand_includes=expand_includes)
    if suf in EXCEL_SPEC_SUFFIXES:
        return parse_excel(p, expand_includes=expand_includes)
    raise ValueError(
        f"Unsupported spec extension '{p.suffix}' for '{p}' (expected .xlsx, .yaml, or .yml)"
    )


def yaml_to_excel(yaml_path: Path, xlsx_path: Path, *, inline: bool = False) -> Path:
    """Convert a soc_sdc v2.0 YAML spec into a styled 8-sheet Excel workbook."""
    spec = parse_yaml_spec(yaml_path, expand_includes=inline)
    return write_excel_from_spec(spec, xlsx_path)


def excel_to_yaml(xlsx_path: Path, yaml_path: Path, *, inline: bool = False) -> Path:
    """Convert an 8-sheet soc_sdc v2.0 Excel workbook into canonical YAML."""
    spec = parse_excel(xlsx_path, expand_includes=inline)
    return write_yaml_spec(spec, yaml_path)
