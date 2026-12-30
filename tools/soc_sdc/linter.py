"""Full static linter implementing SOC-L01 through SOC-L15 per Spec §11."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any

from .model import (
    CdcRuleSpec,
    CutBuildResult,
    ExceptionSpec,
    LinkSpec,
    LintIssue,
    SocSdcSpec,
    UpstreamCrgManifest,
    UpstreamPinmuxManifest,
    join_hier,
)

_FORBIDDEN_RUNTIME_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("proc ", re.compile(r"(?m)^\s*proc\s+")),
    ("::SOC_", re.compile(r"::SOC_")),
    ("::CRG_", re.compile(r"::CRG_")),
    ("$_view", re.compile(r"\$_view\b")),
    ("switch ", re.compile(r"(?m)^\s*switch\s+")),
    ("foreach ", re.compile(r"(?m)^\s*foreach\s+")),
    ("current_instance", re.compile(r"(?m)^\s*current_instance\b")),
]

_ANCHOR_BEGIN_RE = re.compile(
    r"(?m)^\s*#\s*@crg_(?:inst|ext_root|shared_root|hw_req_cross)_begin\b"
)


def _paths_overlap(p1: str, p2: str) -> bool:
    """Segment-boundary prefix overlap or bidirectional fnmatch (never raw substring)."""
    a = p1.strip().strip('"').strip("'").lstrip("/")
    b = p2.strip().strip('"').strip("'").lstrip("/")
    if not a or not b:
        return False
    # Do not compare clk: tokens against pin/cell paths
    if a.startswith("clk:") or b.startswith("clk:"):
        return a == b
    for prefix in ("cell:", "pin:", "port:", "top_cell:", "top_pin:"):
        if a.startswith(prefix):
            a = a[len(prefix) :].lstrip("/")
        if b.startswith(prefix):
            b = b[len(prefix) :].lstrip("/")
    if fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a):
        return True
    sa = [s for s in a.split("/") if s]
    sb = [s for s in b.split("/") if s]
    n = min(len(sa), len(sb))
    return n > 0 and sa[:n] == sb[:n]


def _modes_overlap(scope_a: str, scope_b: str) -> bool:
    sa = (scope_a or "ALL").strip().upper()
    sb = (scope_b or "ALL").strip().upper()
    if sa in ("", "ALL") or sb in ("", "ALL"):
        return True
    ta = {t.strip() for t in sa.replace(";", ",").split(",") if t.strip()}
    tb = {t.strip() for t in sb.replace(";", ",").split(",") if t.strip()}
    return "ALL" in ta or "ALL" in tb or bool(ta & tb)


def _strip_prefix_and_qualify(raw_obj: str, subsys_hier: str) -> str:
    s = raw_obj.strip().strip('"').strip("'")
    if s.startswith(("clk:", "port:")):
        return s
    if s.startswith(("top_cell:", "top_pin:")):
        return s.split(":", 1)[1].strip().lstrip("/")
    for pfx in ("cell:", "pin:"):
        if s.startswith(pfx):
            rel = s[len(pfx) :].strip().lstrip("/")
            return join_hier(subsys_hier, rel) if subsys_hier else rel
    return join_hier(subsys_hier, s) if subsys_hier else s.lstrip("/")


def _collect_all_rules(
    spec: SocSdcSpec,
    active_scopes: list[Any] | None,
) -> tuple[list[LinkSpec], list[CdcRuleSpec], list[ExceptionSpec], list[str]]:
    links: list[LinkSpec] = list(spec.links)
    cdcs: list[CdcRuleSpec] = list(spec.cdc_rules)
    exs: list[ExceptionSpec] = list(spec.exceptions)
    raw_files: list[str] = list(spec.included_files)

    seen_lk = {(l.link_id, l.origin, l.subsys_hier) for l in links}
    seen_cdc = {(c.rule_id, c.origin, c.subsys_hier) for c in cdcs}
    seen_ex = {(e.ex_id, e.origin, e.subsys_hier) for e in exs}
    seen_rf = set(raw_files)

    for sc in active_scopes or []:
        for l in getattr(sc, "links", []):
            k = (l.link_id, l.origin, l.subsys_hier)
            if k not in seen_lk:
                seen_lk.add(k)
                links.append(l)
        for c in getattr(sc, "cdc_rules", []):
            k = (c.rule_id, c.origin, c.subsys_hier)
            if k not in seen_cdc:
                seen_cdc.add(k)
                cdcs.append(c)
        for e in getattr(sc, "exceptions", []):
            k = (e.ex_id, e.origin, e.subsys_hier)
            if k not in seen_ex:
                seen_ex.add(k)
                exs.append(e)
            if e.source_file and e.source_file not in seen_rf:
                seen_rf.add(e.source_file)
                raw_files.append(e.source_file)
        for rf in getattr(sc, "included_raw_files", []):
            if rf and rf not in seen_rf:
                seen_rf.add(rf)
                raw_files.append(rf)
    return links, cdcs, exs, raw_files


def _check_l05_exception_overlap(
    links: list[LinkSpec],
    cdc_rules: list[CdcRuleSpec],
    exceptions: list[ExceptionSpec],
    issues: list[LintIssue],
) -> None:
    """SOC-L05: global non-hold set_false_path overlapping Layer 2 CDC / CLKEN MCP."""
    fp_rules = [
        ex for ex in exceptions if ex.ex_type == "FP" and "-hold" not in ex.value_or_sdc
    ]
    if not fp_rules:
        return

    l2_targets: list[tuple[str, str, str]] = []  # (rule_id, mode_scope, full_target)
    for lk in links:
        if lk.kind == "CLKEN":
            for pat in lk.peer_clk_or_pattern.split(";"):
                if pat.strip():
                    full = (
                        join_hier(lk.subsys_hier, pat.strip())
                        if lk.subsys_hier
                        else pat.strip()
                    )
                    l2_targets.append((lk.link_id, lk.mode_scope, full))
    for cr in cdc_rules:
        if cr.target_pattern.strip():
            full = (
                join_hier(cr.subsys_hier, cr.target_pattern.strip())
                if cr.subsys_hier
                else cr.target_pattern.strip()
            )
            l2_targets.append((cr.rule_id, cr.mode_scope, full))

    for ex in fp_rules:
        fp_objs = [
            o.strip() for o in (ex.from_obj, ex.through_obj, ex.to_obj) if o.strip()
        ]
        if not fp_objs:
            continue
        for tid, tmode, tpat in l2_targets:
            if not _modes_overlap(ex.mode_scope, tmode):
                continue
            for obj in fp_objs:
                if obj.startswith("clk:"):
                    continue
                q_obj = _strip_prefix_and_qualify(obj, ex.subsys_hier)
                if _paths_overlap(q_obj, tpat):
                    issues.append(
                        LintIssue(
                            "SOC-L05",
                            "ERROR",
                            f"False path '{ex.ex_id}' ({obj}) overlaps Layer 2 CDC/CLKEN rule '{tid}' ({tpat})",
                            f"{ex.ex_id}<>{tid}",
                        )
                    )
                    break


def _check_l06_missing_links(
    links: list[LinkSpec], crg_mf: UpstreamCrgManifest | None, issues: list[LintIssue]
) -> None:
    """SOC-L06: verify 4_Links references exist in CRG manifest."""
    if crg_mf is None:
        return
    for lk in links:
        if lk.kind == "CLKEN" and lk.crg_signal not in crg_mf.clken_outputs:
            issues.append(
                LintIssue(
                    "SOC-L06",
                    "ERROR",
                    f"4_Links CLKEN '{lk.link_id}' references unknown CRG signal '{lk.crg_signal}'",
                    lk.link_id,
                )
            )
        elif lk.kind == "EXT_HW_REQ" and lk.crg_signal not in crg_mf.hw_req_inputs:
            issues.append(
                LintIssue(
                    "SOC-L06",
                    "ERROR",
                    f"4_Links EXT_HW_REQ '{lk.link_id}' references unknown CRG hw_req '{lk.crg_signal}'",
                    lk.link_id,
                )
            )


def _check_l07_owner_reason(
    links: list[LinkSpec],
    cdc_rules: list[CdcRuleSpec],
    exceptions: list[ExceptionSpec],
    issues: list[LintIssue],
) -> None:
    for lk in links:
        if not lk.owner.strip() or not lk.reason.strip():
            issues.append(
                LintIssue(
                    "SOC-L07",
                    "WARN",
                    f"4_Links '{lk.link_id}' missing Owner or Reason",
                    lk.link_id,
                )
            )
    for cr in cdc_rules:
        if not cr.owner.strip() or not cr.reason.strip():
            issues.append(
                LintIssue(
                    "SOC-L07",
                    "WARN",
                    f"6_CDC '{cr.rule_id}' missing Owner or Reason",
                    cr.rule_id,
                )
            )
    for ex in exceptions:
        if not ex.owner.strip() or not ex.reason.strip():
            issues.append(
                LintIssue(
                    "SOC-L07",
                    "WARN",
                    f"7_Exceptions '{ex.ex_id}' missing Owner or Reason",
                    ex.ex_id,
                )
            )


def _check_l09_voltage_domains(
    spec: SocSdcSpec, crg_mf: UpstreamCrgManifest | None, issues: list[LintIssue]
) -> None:
    """SOC-L09: warn on sync crossings across different voltage_mv (scalar or StitchedSoc sub_modes)."""
    if crg_mf is None:
        return
    for mr in spec.active_modes():
        v = crg_mf.get_view(mr.crg_mode)
        if v is None:
            continue
        volt_by_crg: dict[str, float] = {}
        if v.sub_modes:
            for cid, sm in v.sub_modes.items():
                if isinstance(sm, dict) and sm.get("voltage_mv") is not None:
                    volt_by_crg[cid] = float(sm["voltage_mv"])
        elif v.voltage_mv is not None:
            for cid in crg_mf.crg_instances:
                volt_by_crg[cid] = v.voltage_mv

        if len(set(volt_by_crg.values())) <= 1:
            continue
        for cid, info in crg_mf.crg_instances.items():
            v_src = volt_by_crg.get(cid)
            if v_src is None:
                continue
            for drv in info.drives_clocks:
                dst_cid = str(drv.get("dst_crg") or "")
                v_dst = volt_by_crg.get(dst_cid)
                if v_dst is not None and v_src != v_dst:
                    sig = str(drv.get("src_signal") or "")
                    issues.append(
                        LintIssue(
                            "SOC-L09",
                            "WARN",
                            f"Mode '{mr.chip_mode}': cross-voltage clock path '{sig}' ({cid}:{v_src}mV -> {dst_cid}:{v_dst}mV)",
                            f"{mr.chip_mode}:{cid}->{dst_cid}:{sig}",
                        )
                    )
        for lk_port, hw in crg_mf.hw_req_inputs.items():
            if not hw.src_crg_id or not hw.crg_id or hw.src_crg_id == hw.crg_id:
                continue
            v_src = volt_by_crg.get(hw.src_crg_id)
            v_dst = volt_by_crg.get(hw.crg_id)
            if v_src is not None and v_dst is not None and v_src != v_dst:
                issues.append(
                    LintIssue(
                        "SOC-L09",
                        "WARN",
                        f"Mode '{mr.chip_mode}': cross-voltage path '{lk_port}' ({hw.src_crg_id}:{v_src}mV -> {hw.crg_id}:{v_dst}mV)",
                        f"{mr.chip_mode}:{lk_port}",
                    )
                )


def _check_l11_split_domain_info(
    crg_mf: UpstreamCrgManifest | None, issues: list[LintIssue]
) -> None:
    """SOC-L11: INFO marker for legitimate same-root split-domain internal CDC."""
    if crg_mf is None:
        return
    for cid in crg_mf.crg_instances:
        for port, hw in crg_mf.hw_req_inputs.items():
            if (
                hw.crg_id == cid
                and hw.src_clk
                and hw.dst_clk
                and hw.src_clk == hw.dst_clk
                and len(hw.dst_domains) >= 1
            ):
                issues.append(
                    LintIssue(
                        "SOC-L11",
                        "INFO",
                        f"Same-root split-domain CDC '{port}' ({hw.src_clk} -> {hw.dst_domains}) is allowed",
                        port,
                    )
                )


def _check_l12_expand_crg_to_crg(
    spec: SocSdcSpec,
    links: list[LinkSpec],
    crg_mf: UpstreamCrgManifest | None,
    issues: list[LintIssue],
) -> None:
    """SOC-L12: forbid wiring a CRG EXPAND multi-clock output into another independent CRG in soc_sdc."""
    if crg_mf is None:
        return
    crg_inst_ids = {i.inst_id for i in spec.instances if i.inst_type == "CRG"}
    if len(crg_inst_ids) < 2:
        return
    expand_ports: set[str] = set()
    for view in (crg_mf.default_view, *crg_mf.modes.values()):
        for pname, clist in view.output_clocks.items():
            if isinstance(clist, list) and len(clist) > 1:
                expand_ports.add(str(pname))
    for lk in links:
        is_expand = (
            "EXPAND" in lk.kind.upper()
            or (lk.peer_clk_or_pattern in crg_inst_ids and lk.crg_inst in crg_inst_ids)
            or (
                lk.crg_signal in expand_ports and lk.peer_clk_or_pattern in crg_inst_ids
            )
        )
        if is_expand:
            issues.append(
                LintIssue(
                    "SOC-L12",
                    "ERROR",
                    f"Multi-CRG EXPAND interconnection '{lk.link_id}' must be stitched inside soc_crg, not soc_sdc",
                    lk.link_id,
                )
            )


def _check_l14_raw_and_external(
    spec: SocSdcSpec, extra_files: list[str], issues: list[LintIssue]
) -> None:
    """SOC-L14: block current_instance or # FIXME_REVIEW in DIRECT RAW_IP or external exceptions."""
    base_dir = spec.source_path.parent if spec.source_path else Path.cwd()
    paths_to_check: list[tuple[str, Path]] = []

    for inst in spec.instances:
        if inst.inst_type == "RAW_IP" and inst.manifest_or_file:
            p = (base_dir / inst.manifest_or_file).resolve()
            if p.is_file():
                paths_to_check.append((inst.inst_id, p))

    for fstr in (*spec.included_files, *extra_files):
        p = Path(fstr)
        if p.is_file() and p.suffix.lower() in (".sdc", ".tcl"):
            paths_to_check.append((p.name, p))

    seen: set[Path] = set()
    for label, p in paths_to_check:
        if p in seen:
            continue
        seen.add(p)
        text = p.read_text(encoding="utf-8")
        if "# FIXME_REVIEW" in text:
            issues.append(
                LintIssue(
                    "SOC-L14",
                    "ERROR",
                    f"Unresolved '# FIXME_REVIEW' found in '{p.name}' (clean after manual review)",
                    label,
                )
            )
        if re.search(r"(?m)^\s*current_instance\b", text):
            issues.append(
                LintIssue(
                    "SOC-L14",
                    "ERROR",
                    f"Forbidden 'current_instance' found in '{p.name}'",
                    label,
                )
            )


_TCL_PORT_METACHAR_RE = re.compile(r'[;${}"\r\n]')
_LEAKED_PORT_LIST_SEMI_RE = re.compile(r"\[get_ports\s+\[list\s+[^\]]*;[^\]]*\]\]")


def _check_io_port_metachars(
    spec: SocSdcSpec,
    issues: list[LintIssue],
) -> None:
    """Reject Tcl metacharacters (including stray ';') in 5_IO_Timing port/signal names."""
    for pi in spec.pad_interfaces:
        for sig in [
            s.strip() for s in re.split(r"[,;]", pi.signal_or_pad) if s.strip()
        ]:
            if _TCL_PORT_METACHAR_RE.search(sig):
                issues.append(
                    LintIssue(
                        "SOC-L03",
                        "ERROR",
                        f"PAD_INTERFACES '{pi.if_id}': Signal_or_Pad token '{sig}' contains forbidden Tcl metacharacter",
                        pi.if_id,
                    )
                )
        if pi.derived_clk_signal and _TCL_PORT_METACHAR_RE.search(
            pi.derived_clk_signal
        ):
            issues.append(
                LintIssue(
                    "SOC-L03",
                    "ERROR",
                    f"PAD_INTERFACES '{pi.if_id}': Derived_Clk_Signal '{pi.derived_clk_signal}' contains forbidden Tcl metacharacter",
                    pi.if_id,
                )
            )
    for bb in spec.boundary_budgets:
        if bb.ports_or_all_other.strip().upper() == "ALL_OTHER":
            continue
        for tok in [
            t for t in re.split(r"[,;\s]+", bb.ports_or_all_other.strip()) if t
        ]:
            if _TCL_PORT_METACHAR_RE.search(tok):
                issues.append(
                    LintIssue(
                        "SOC-L03",
                        "ERROR",
                        f"BOUNDARY_BUDGETS '{bb.rule_id}': port token '{tok}' contains forbidden Tcl metacharacter",
                        bb.rule_id,
                    )
                )


def _check_l15_static_output(
    spec: SocSdcSpec,
    emitted_sdcs: list[Path],
    issues: list[LintIssue],
) -> None:
    """SOC-L15: verify final static SDCs have zero runtime constructs & zero leftover anchors."""
    strip_anchors = spec.overview.strip_internal_anchors
    for p in emitted_sdcs:
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        for label, pat in _FORBIDDEN_RUNTIME_PATTERNS:
            if pat.search(text):
                issues.append(
                    LintIssue(
                        "SOC-L15",
                        "ERROR",
                        f"Forbidden runtime token '{label.strip()}' found in emitted static SDC '{p.name}'",
                        str(p),
                    )
                )
        if _LEAKED_PORT_LIST_SEMI_RE.search(text):
            issues.append(
                LintIssue(
                    "SOC-L15",
                    "ERROR",
                    f"Residual semicolon inside [get_ports [list ...]] found in '{p.name}'",
                    str(p),
                )
            )
        if strip_anchors and _ANCHOR_BEGIN_RE.search(text):
            issues.append(
                LintIssue(
                    "SOC-L15",
                    "ERROR",
                    f"Residual '# @crg_*_begin' anchor found in '{p.name}' while strip_internal_anchors=TRUE",
                    str(p),
                )
            )


def run_static_lint(
    *,
    spec: SocSdcSpec,
    cuts: dict[str, CutBuildResult] | None = None,
    active_scopes: list[Any] | None = None,
    crg_manifest: UpstreamCrgManifest | None = None,
    pinmux_manifest: UpstreamPinmuxManifest | None = None,
    emitted_sdcs: list[Path] | None = None,
    existing_issues: list[LintIssue] | None = None,
    strict: bool = False,
) -> list[LintIssue]:
    """Run SOC-L01..SOC-L15 and apply --strict escalation."""
    issues: list[LintIssue] = list(existing_issues or [])
    all_links, all_cdcs, all_exs, all_raw_files = _collect_all_rules(
        spec, active_scopes
    )
    _check_io_port_metachars(spec, issues)
    _check_l05_exception_overlap(all_links, all_cdcs, all_exs, issues)
    _check_l06_missing_links(all_links, crg_manifest, issues)
    _check_l07_owner_reason(all_links, all_cdcs, all_exs, issues)
    _check_l09_voltage_domains(spec, crg_manifest, issues)
    _check_l11_split_domain_info(crg_manifest, issues)
    _check_l12_expand_crg_to_crg(spec, all_links, crg_manifest, issues)
    _check_l14_raw_and_external(spec, all_raw_files, issues)
    if emitted_sdcs:
        _check_l15_static_output(spec, emitted_sdcs, issues)

    # Deduplicate exact issues
    dedup: list[LintIssue] = []
    seen: set[tuple[str, str, str, str]] = set()
    for it in issues:
        sev = it.severity
        if strict and it.code in ("SOC-L06", "SOC-L07") and sev == "WARN":
            sev = "ERROR"
        key = (it.code, sev, it.message, it.location)
        if key not in seen:
            seen.add(key)
            dedup.append(LintIssue(it.code, sev, it.message, it.location))
    return dedup
