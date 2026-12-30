"""Physical hierarchy tree traversal, 4-anchor CRG pruning, and two-bucket splitter."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .model import (
    CdcRuleSpec,
    CrgViewSnapshot,
    CutProfile,
    ExceptionSpec,
    InstanceSpec,
    LinkSpec,
    LintIssue,
    MacroClockSpec,
    SocSdcSpec,
    SubsysHandoff,
    UpstreamCrgManifest,
    escape_tcl_brackets,
    is_within,
    join_hier,
    norm_hier,
)
from .upstream import load_subsys_handoff


@dataclass
class SubsysNode:
    inst_id: str
    abs_hier: str
    rel_hier: str
    default_cut: str
    parent_id: str = ""
    handoff: SubsysHandoff | None = None
    children: list[SubsysNode] = field(default_factory=list)


@dataclass
class ActiveCutScope:
    cut_profile: CutProfile
    partition_views: dict[str, str] = field(default_factory=dict)
    etm_partitions: list[str] = field(default_factory=list)
    etm_inst_ids: set[str] = field(default_factory=set)
    hard_macros: list[tuple[str, str]] = field(
        default_factory=list
    )  # (inst_id, abs_hier)
    raw_ips: list[InstanceSpec] = field(default_factory=list)
    macro_clocks: list[MacroClockSpec] = field(default_factory=list)
    links: list[LinkSpec] = field(default_factory=list)
    cdc_rules: list[CdcRuleSpec] = field(default_factory=list)
    exceptions: list[ExceptionSpec] = field(default_factory=list)
    included_raw_files: list[str] = field(default_factory=list)


@dataclass
class CrgPruneResult:
    crg_body_lines: list[str] = field(default_factory=list)
    crg_l2_cdc_lines: list[str] = field(default_factory=list)
    pruned_shared_clks: set[str] = field(default_factory=set)
    reemitted_shared_roots: list[dict[str, Any]] = field(default_factory=list)
    dynamically_downgraded_hw_reqs: list[dict[str, Any]] = field(default_factory=list)


def _load_child_handoff(
    node: SubsysNode,
    handoff_path: Path,
    visited_paths: set[Path],
    issues: list[LintIssue],
) -> None:
    resolved = handoff_path.resolve()
    if resolved in visited_paths:
        issues.append(
            LintIssue(
                "SOC-L08",
                "ERROR",
                f"Cycle detected in subsystem handoff chain at '{node.inst_id}' ({resolved})",
                node.inst_id,
            )
        )
        return
    if not resolved.is_file():
        issues.append(
            LintIssue(
                "SOC-L08",
                "ERROR",
                f"Subsystem handoff file not found for '{node.inst_id}': {resolved}",
                node.inst_id,
            )
        )
        return

    visited_paths = set(visited_paths) | {resolved}
    ho = load_subsys_handoff(resolved)
    node.handoff = ho

    for ch in ho.child_subsystems:
        cid = str(ch.get("inst_id") or "")
        crel = norm_hier(str(ch.get("rel_hier") or ""))
        cho_file = str(ch.get("handoff_file") or "")
        cdef = str(ch.get("default_cut") or "rtl").lower()
        cabs = join_hier(node.abs_hier, crel)
        child_node = SubsysNode(
            inst_id=cid,
            abs_hier=cabs,
            rel_hier=crel,
            default_cut=cdef,
            parent_id=node.inst_id,
        )
        if cho_file:
            _load_child_handoff(
                child_node, resolved.parent / cho_file, visited_paths, issues
            )
        node.children.append(child_node)


def build_hierarchy_tree(spec: SocSdcSpec) -> tuple[list[SubsysNode], list[LintIssue]]:
    """Build physical SUBSYS hierarchy tree and check SOC-L08 integrity."""
    issues: list[LintIssue] = []
    base_dir = spec.source_path.parent if spec.source_path else Path.cwd()
    subsys_specs = {
        inst.inst_id: inst for inst in spec.instances if inst.inst_type == "SUBSYS"
    }

    nodes: dict[str, SubsysNode] = {}
    for inst in subsys_specs.values():
        nodes[inst.inst_id] = SubsysNode(
            inst_id=inst.inst_id,
            abs_hier=norm_hier(inst.hier_path),
            rel_hier=norm_hier(inst.hier_path),
            default_cut=inst.default_cut
            if inst.default_cut in ("rtl", "ilm", "etm")
            else "rtl",
            parent_id=inst.parent_inst.strip(),
        )

    # Link parent -> child from 2_Instances
    roots: list[SubsysNode] = []
    for inst in subsys_specs.values():
        node = nodes[inst.inst_id]
        if node.parent_id:
            if node.parent_id not in nodes:
                issues.append(
                    LintIssue(
                        "SOC-L08",
                        "ERROR",
                        f"SUBSYS '{inst.inst_id}' references unknown Parent_Inst '{node.parent_id}'",
                        inst.inst_id,
                    )
                )
                roots.append(node)
                continue
            parent = nodes[node.parent_id]
            if parent.abs_hier and not is_within(node.abs_hier, parent.abs_hier):
                issues.append(
                    LintIssue(
                        "SOC-L08",
                        "ERROR",
                        f"SUBSYS '{inst.inst_id}' Hier_Path '{node.abs_hier}' is not within parent '{parent.inst_id}' ('{parent.abs_hier}')",
                        inst.inst_id,
                    )
                )
            parent.children.append(node)
        else:
            roots.append(node)

    # Detect cycles in 2_Instances parent links
    visiting: set[str] = set()
    visited: set[str] = set()

    def _dfs_cycle(n: SubsysNode) -> None:
        if n.inst_id in visiting:
            issues.append(
                LintIssue(
                    "SOC-L08",
                    "ERROR",
                    f"Hierarchy cycle detected involving SUBSYS '{n.inst_id}'",
                    n.inst_id,
                )
            )
            return
        if n.inst_id in visited:
            return
        visiting.add(n.inst_id)
        for ch in n.children:
            _dfs_cycle(ch)
        visiting.remove(n.inst_id)
        visited.add(n.inst_id)

    for r in roots:
        _dfs_cycle(r)
    for n in nodes.values():
        if n.inst_id not in visited:
            _dfs_cycle(n)

    # Load handoff.yaml for SUBSYS nodes (only attach child_subsystems if not already declared in 2_Instances)
    for inst in subsys_specs.values():
        if not inst.manifest_or_file:
            continue
        node = nodes[inst.inst_id]
        ho_path = (base_dir / inst.manifest_or_file).resolve()
        if not ho_path.is_file():
            issues.append(
                LintIssue(
                    "SOC-L08",
                    "ERROR",
                    f"SUBSYS '{inst.inst_id}' handoff file not found: {ho_path}",
                    inst.inst_id,
                )
            )
            continue
        ho = load_subsys_handoff(ho_path)
        node.handoff = ho
        existing_child_ids = {c.inst_id for c in node.children}
        for ch in ho.child_subsystems:
            cid = str(ch.get("inst_id") or "")
            if cid in existing_child_ids:
                continue
            crel = norm_hier(str(ch.get("rel_hier") or ""))
            cho_file = str(ch.get("handoff_file") or "")
            cdef = str(ch.get("default_cut") or "rtl").lower()
            child_node = SubsysNode(
                inst_id=cid,
                abs_hier=join_hier(node.abs_hier, crel),
                rel_hier=crel,
                default_cut=cdef,
                parent_id=node.inst_id,
            )
            if cho_file:
                _load_child_handoff(
                    child_node, ho_path.parent / cho_file, {ho_path}, issues
                )
            node.children.append(child_node)

    return roots, issues


def _resolve_node_view(node: SubsysNode, cut_profile: CutProfile) -> str:
    if node.abs_hier and node.abs_hier in cut_profile.overrides:
        return cut_profile.overrides[node.abs_hier]
    if node.inst_id in cut_profile.overrides:
        return cut_profile.overrides[node.inst_id]
    if cut_profile.force_default or cut_profile.has_explicit_default:
        return cut_profile.default_view
    if node.default_cut in ("rtl", "ilm", "etm"):
        return node.default_cut
    return cut_profile.default_view


def _handoff_macro_clock_to_spec(
    mc: dict[str, Any], node: SubsysNode
) -> MacroClockSpec:
    inst_id = str(mc.get("inst_id") or node.inst_id)
    abs_h = node.abs_hier
    if node.handoff is not None and inst_id != node.inst_id:
        for entry in (*node.handoff.hard_macros, *node.handoff.raw_ips):
            if str(entry.get("inst_id") or "") == inst_id:
                abs_h = join_hier(node.abs_hier, str(entry.get("rel_hier") or ""))
                break
    return MacroClockSpec(
        clk_name=str(mc.get("clk_name") or ""),
        inst_id=inst_id,
        target_type=str(mc.get("target_type") or "PIN").upper(),
        rel_pin_or_port=str(mc.get("rel_pin_or_port") or ""),
        period_ns=float(mc.get("period_ns") or 10.0),
        duty_pct=float(mc.get("duty_pct") if mc.get("duty_pct") is not None else 50.0),
        domain=str(mc.get("domain") or ""),
        mode_scope=str(mc.get("mode_scope") or "ALL"),
        cut_scope=str(mc.get("cut_scope") or "ALL").upper(),
        notes=str(mc.get("notes") or ""),
        origin=node.inst_id,
        abs_hier=abs_h,
    )


def _handoff_link_to_spec(lk: dict[str, Any], node: SubsysNode) -> LinkSpec:
    return LinkSpec(
        link_id=str(lk.get("link_id") or ""),
        kind=str(lk.get("kind") or "CLKEN").upper(),
        mode_scope=str(lk.get("mode_scope") or "ALL"),
        view_scope=str(lk.get("view_scope") or "INTERNAL").upper(),
        crg_inst=str(lk.get("crg_inst") or ""),
        crg_signal=str(lk.get("crg_signal") or ""),
        peer_clk_or_pattern=str(
            lk.get("peer_pattern") or lk.get("peer_clk_or_pattern") or ""
        ),
        owner=str(lk.get("owner") or ""),
        reason=str(lk.get("reason") or ""),
        origin=node.inst_id,
        subsys_hier=node.abs_hier,
    )


def _handoff_cdc_to_spec(rule: dict[str, Any], node: SubsysNode) -> CdcRuleSpec:
    margin_v = rule.get("margin")
    bus_v = rule.get("bus_factor")
    return CdcRuleSpec(
        rule_id=str(rule.get("rule_id") or ""),
        rule_type=str(rule.get("rule_type") or rule.get("type") or "BRIDGE").upper(),
        mode_scope=str(rule.get("mode_scope") or "ALL"),
        view_scope=str(rule.get("view_scope") or "INTERNAL").upper(),
        src_clk=str(rule.get("src_clk") or "ANY"),
        dst_clk=str(rule.get("dst_clk") or "ANY"),
        ref_or_template_or_file=str(
            rule.get("ref_or_template_or_file") or rule.get("template") or ""
        ),
        target_pattern=str(rule.get("target_pattern") or ""),
        stages=int(rule.get("stages") or 2),
        margin=None if margin_v is None else float(margin_v),
        bus_factor=None if bus_v is None else float(bus_v),
        owner=str(rule.get("owner") or ""),
        reason=str(rule.get("reason") or ""),
        origin=node.inst_id,
        subsys_hier=node.abs_hier,
    )


def _handoff_ex_to_spec(ex: dict[str, Any], node: SubsysNode) -> ExceptionSpec:
    return ExceptionSpec(
        ex_id=str(ex.get("ex_id") or ""),
        ex_type=str(ex.get("ex_type") or ex.get("type") or "FP").upper(),
        mode_scope=str(ex.get("mode_scope") or "ALL"),
        stage_scope=str(ex.get("stage_scope") or "ALL").upper(),
        view_scope=str(ex.get("view_scope") or "INTERNAL").upper(),
        from_obj=str(ex.get("from_obj") or ""),
        through_obj=str(ex.get("through_obj") or ""),
        to_obj=str(ex.get("to_obj") or ""),
        value_or_sdc=str(ex.get("value_or_sdc") or ""),
        owner=str(ex.get("owner") or ""),
        reason=str(ex.get("reason") or ""),
        origin=node.inst_id,
        subsys_hier=node.abs_hier,
        source_file=str(ex.get("source_file") or ""),
    )


def collect_active_cut_scope(
    spec: SocSdcSpec,
    roots: list[SubsysNode],
    cut_profile: CutProfile,
) -> ActiveCutScope:
    """Step 1: DFS physical hierarchy tree and collect surviving rules/instances for cut_profile."""
    scope = ActiveCutScope(cut_profile=cut_profile)
    base_dir = spec.source_path.parent if spec.source_path else Path.cwd()
    inst_by_id = {i.inst_id: i for i in spec.instances}

    visited_visit: set[str] = set()

    def _visit(node: SubsysNode) -> None:
        if node.inst_id in visited_visit:
            return
        visited_visit.add(node.inst_id)
        view = _resolve_node_view(node, cut_profile)
        scope.partition_views[node.abs_hier or node.inst_id] = view
        ho = node.handoff

        if view == "etm":
            if node.abs_hier:
                scope.etm_partitions.append(node.abs_hier)
            scope.etm_inst_ids.add(node.inst_id)
            if ho is not None:
                for mc in ho.macro_clocks:
                    mspec = _handoff_macro_clock_to_spec(mc, node)
                    if mspec.cut_scope == "ETM_ONLY" or (
                        mspec.cut_scope == "ALL"
                        and mspec.target_type in ("PORT", "VIRTUAL")
                    ):
                        scope.macro_clocks.append(mspec)
            # Stop recursing into ETM black box
            return

        allowed_views = {"INTERNAL", "INTERFACE"} if view == "rtl" else {"INTERFACE"}
        if ho is not None:
            for hm in ho.hard_macros:
                scope.hard_macros.append(
                    (
                        str(hm.get("inst_id") or ""),
                        join_hier(node.abs_hier, str(hm.get("rel_hier") or "")),
                    )
                )
            for rip in ho.raw_ips:
                sdc_rel = str(rip.get("sdc_file") or "")
                sdc_abs = (
                    str((ho.source_path.parent / sdc_rel).resolve())
                    if (ho.source_path and sdc_rel)
                    else sdc_rel
                )
                if sdc_abs:
                    scope.included_raw_files.append(sdc_abs)
                scope.raw_ips.append(
                    InstanceSpec(
                        inst_id=str(rip.get("inst_id") or ""),
                        inst_type="RAW_IP",
                        hier_path=join_hier(
                            node.abs_hier, str(rip.get("rel_hier") or "")
                        ),
                        manifest_or_file=sdc_abs,
                        integration_mode=str(
                            rip.get("integration_mode") or "HIER_VAR"
                        ).upper(),
                        hier_var_name=str(rip.get("hier_var_name") or ""),
                    )
                )
            for mc in ho.macro_clocks:
                mspec = _handoff_macro_clock_to_spec(mc, node)
                if mspec.cut_scope != "ETM_ONLY":
                    scope.macro_clocks.append(mspec)
            for lk in ho.links:
                lspec = _handoff_link_to_spec(lk, node)
                if lspec.view_scope in allowed_views:
                    scope.links.append(lspec)
            for cr in ho.cdc_rules:
                cspec = _handoff_cdc_to_spec(cr, node)
                if cspec.view_scope in allowed_views:
                    scope.cdc_rules.append(cspec)
            for ex in ho.exceptions:
                espec = _handoff_ex_to_spec(ex, node)
                if espec.view_scope in allowed_views:
                    scope.exceptions.append(espec)

        if view == "rtl":
            for child in node.children:
                _visit(child)

    for root in roots:
        _visit(root)

    # Top-level HARD_MACRO and RAW_IP
    for inst in spec.instances:
        if inst.inst_type == "HARD_MACRO":
            if any(is_within(inst.hier_path, ep) for ep in scope.etm_partitions):
                continue
            scope.hard_macros.append((inst.inst_id, norm_hier(inst.hier_path)))
        elif inst.inst_type == "RAW_IP":
            if any(is_within(inst.hier_path, ep) for ep in scope.etm_partitions):
                continue
            sdc_abs = (
                str((base_dir / inst.manifest_or_file).resolve())
                if inst.manifest_or_file
                else ""
            )
            if sdc_abs:
                scope.included_raw_files.append(sdc_abs)
            scope.raw_ips.append(
                InstanceSpec(
                    inst_id=inst.inst_id,
                    inst_type="RAW_IP",
                    hier_path=norm_hier(inst.hier_path),
                    manifest_or_file=sdc_abs,
                    integration_mode=inst.integration_mode or "HIER_VAR",
                    hier_var_name=inst.hier_var_name,
                    notes=inst.notes,
                )
            )

    # Top-level 3_Macro_Clocks (respect Cut_Scope == ETM_ONLY)
    for mc in spec.macro_clocks:
        target_inst = inst_by_id.get(mc.inst_id)
        abs_h = norm_hier(target_inst.hier_path) if target_inst else ""
        is_etm_target = (mc.inst_id in scope.etm_inst_ids) or any(
            is_within(abs_h, ep) for ep in scope.etm_partitions
        )
        if mc.cut_scope == "ETM_ONLY" and not is_etm_target:
            continue
        if (
            mc.cut_scope != "ETM_ONLY"
            and mc.target_type == "PIN"
            and target_inst
            and target_inst.inst_type != "SUBSYS"
            and is_etm_target
        ):
            continue
        scope.macro_clocks.append(
            MacroClockSpec(
                clk_name=mc.clk_name,
                inst_id=mc.inst_id,
                target_type=mc.target_type,
                rel_pin_or_port=mc.rel_pin_or_port,
                period_ns=mc.period_ns,
                duty_pct=mc.duty_pct,
                domain=mc.domain,
                mode_scope=mc.mode_scope,
                cut_scope=mc.cut_scope,
                notes=mc.notes,
                origin="top",
                abs_hier=abs_h,
            )
        )

    # Top-level links, CDC, exceptions (ordered AFTER subsystem rules so top wins)
    scope.links.extend(spec.links)
    scope.cdc_rules.extend(spec.cdc_rules)
    scope.exceptions.extend(spec.exceptions)
    return scope


def compute_pruned_crgs(
    crg_container_hier: str,
    crg_manifest: UpstreamCrgManifest,
    etm_partitions: list[str],
) -> set[str]:
    """Step 2: Identify CRG instances whose full physical path falls within any ETM partition."""
    pruned: set[str] = set()
    if not etm_partitions:
        return pruned
    for cid, info in crg_manifest.crg_instances.items():
        full_crg_hier = join_hier(crg_container_hier, info.rel_hier)
        if any(is_within(full_crg_hier, ep) for ep in etm_partitions):
            pruned.add(cid)
    return pruned


def _lookup_duty_cycle(
    sr: dict[str, Any],
    clock_inputs: list[dict[str, Any]],
) -> float:
    dc = sr.get("duty_cycle")
    if dc is not None:
        return float(dc)
    clk = str(sr.get("clock") or "")
    for ci in clock_inputs:
        if ci.get("port") == clk and ci.get("duty_cycle") is not None:
            return float(ci["duty_cycle"])
    return 50.0


def _reemit_shared_root_cmd(
    sr: dict[str, Any],
    surviving_pins: list[dict[str, Any]],
    crg_hp: str,
    view: CrgViewSnapshot,
    clock_inputs: list[dict[str, Any]],
) -> str:
    """Re-emit create_clock for target_kind='crg_pins' using Manifest v1.2 period_ns & duty_cycle."""
    clk = str(sr["clock"])
    # Manifest v1.2 (soc_crg commit 2107aa8) carries self-contained period_ns & duty_cycle;
    # fall back to view.clock_periods_ns / clock_inputs only for older manifests.
    per = sr.get("period_ns")
    if per is None:
        per = view.clock_periods_ns.get(clk)
    if per is None:
        raise ValueError(f"Missing period_ns for shared_root_clock '{clk}'")
    period = float(per)
    duty = (
        float(sr["duty_cycle"])
        if sr.get("duty_cycle") is not None
        else _lookup_duty_cycle(sr, clock_inputs)
    )
    wf = f"{{0.0000 {period * duty / 100.0:.4f}}}"

    if len(surviving_pins) == 1:
        tgt = f'[get_pins "{escape_tcl_brackets(crg_hp + str(surviving_pins[0]["rel_pin"]))}"]'
    else:
        plist = " ".join(
            f'"{escape_tcl_brackets(crg_hp + str(p["rel_pin"]))}"'
            for p in surviving_pins
        )
        tgt = f"[get_pins [list {plist}]]"

    return f"create_clock -name {clk} -period {period:.4f} -waveform {wf} {tgt}"


def _brace_delta(line: str) -> int:
    # Strip comments conservatively (not inside quotes)
    return line.count("{") - line.count("}")


def _is_l2_start(stripped: str) -> bool:
    if stripped.startswith("# 5. Layer 2"):
        return True
    return stripped.startswith(
        (
            "set_max_delay ",
            "set _sync_cell ",
            "set _mb_src ",
            "set _data ",
        )
    )


def _is_body_cmd(stripped: str) -> bool:
    if stripped.startswith("set_false_path ") and " -hold" in stripped:
        return False
    return stripped.startswith(
        (
            "create_clock ",
            "create_generated_clock ",
            "set_case_analysis ",
            "set_clock_sense ",
            "set_sense ",
            "set_false_path ",
        )
    )


def prune_and_split_crg_core_sdc(
    lines: list[str],
    *,
    crg_inst_id: str,
    crg_hp: str,
    pruned_crgs: set[str],
    view: CrgViewSnapshot,
    clock_inputs: list[dict[str, Any]],
    strip_internal_anchors: bool = True,
) -> CrgPruneResult:
    """Step 3: Strict 4-anchor state machine with two-bucket split (Section 3 vs Section 7)."""
    res = CrgPruneResult()
    shared_by_clk = {
        str(sr.get("clock")): sr for sr in view.shared_root_clocks if sr.get("clock")
    }

    inst_cid: str | None = None
    in_ext_depth = 0
    in_shared_clk: str | None = None
    shared_buf: list[str] = []
    cross_hdr: tuple[str, str, str] | None = None
    in_l2_section = False
    l2_brace_depth = 0

    for raw in lines:
        s = raw.strip()

        if s.startswith("# @crg_"):
            parts = s.split()
            tag = parts[1] if len(parts) >= 2 else ""

            if tag == "@crg_inst_begin":
                if inst_cid is not None:
                    raise ValueError(f"Nested @crg_inst_begin not allowed: {s}")
                inst_cid = parts[2]
                in_l2_section = False
                l2_brace_depth = 0
                if not strip_internal_anchors and inst_cid not in pruned_crgs:
                    res.crg_body_lines.append(raw)
                continue

            if tag == "@crg_inst_end":
                if inst_cid is None or (len(parts) >= 3 and parts[2] != inst_cid):
                    raise ValueError(
                        f"Unmatched @crg_inst_end: {s} (open={inst_cid!r})"
                    )
                if in_ext_depth > 0:
                    raise ValueError(
                        f"Unclosed @crg_ext_root inside @crg_inst {inst_cid}"
                    )
                if not strip_internal_anchors and inst_cid not in pruned_crgs:
                    res.crg_body_lines.append(raw)
                inst_cid = None
                in_l2_section = False
                l2_brace_depth = 0
                continue

            if tag == "@crg_ext_root_begin":
                in_ext_depth += 1
                if not strip_internal_anchors and (
                    inst_cid is None or inst_cid not in pruned_crgs
                ):
                    res.crg_body_lines.append(raw)
                continue

            if tag == "@crg_ext_root_end":
                if in_ext_depth <= 0:
                    raise ValueError(f"Unmatched @crg_ext_root_end: {s}")
                in_ext_depth -= 1
                if not strip_internal_anchors and (
                    inst_cid is None or inst_cid not in pruned_crgs
                ):
                    res.crg_body_lines.append(raw)
                continue

            if tag == "@crg_shared_root_begin":
                in_shared_clk = parts[2]
                shared_buf = []
                if not strip_internal_anchors:
                    shared_buf.append(raw)
                continue

            if tag == "@crg_shared_root_end":
                if in_shared_clk is None:
                    raise ValueError(f"Unmatched @crg_shared_root_end: {s}")
                clk = in_shared_clk
                sr = shared_by_clk.get(clk)
                pins = list(sr.get("pins") or []) if sr else []
                any_pruned = any(
                    str(p.get("crg_id") or "") in pruned_crgs for p in pins
                )
                if not any_pruned:
                    res.crg_body_lines.extend(shared_buf)
                    if not strip_internal_anchors:
                        res.crg_body_lines.append(raw)
                else:
                    surviving = [
                        p for p in pins if str(p.get("crg_id") or "") not in pruned_crgs
                    ]
                    if surviving and sr is not None:
                        tkind = str(sr.get("target_kind") or "crg_pins")
                        if tkind != "crg_pins":
                            # target_kind is 'port' or 'macro_pin': original create_clock target is
                            # outside pruned CRGs, so preserve the original block verbatim.
                            res.crg_body_lines.extend(shared_buf)
                            if not strip_internal_anchors:
                                res.crg_body_lines.append(raw)
                        else:
                            cmd = _reemit_shared_root_cmd(
                                sr, surviving, crg_hp, view, clock_inputs
                            )
                            res.crg_body_lines.append(
                                f"# Re-emitted shared root clock '{clk}' for surviving pins after ETM pruning"
                            )
                            res.crg_body_lines.append(cmd)
                            res.reemitted_shared_roots.append(
                                {
                                    "clock": clk,
                                    "surviving_pins": [
                                        p.get("rel_pin") for p in surviving
                                    ],
                                    "surviving_crgs": [
                                        p.get("crg_id") for p in surviving
                                    ],
                                }
                            )
                    else:
                        res.pruned_shared_clks.add(clk)
                in_shared_clk = None
                shared_buf = []
                continue

            if tag == "@crg_hw_req_cross_begin":
                if len(parts) < 5:
                    raise ValueError(f"Malformed @crg_hw_req_cross_begin: {s}")
                dst_c, src_c, hw_port = parts[2], parts[3], parts[4]
                cross_hdr = (dst_c, src_c, hw_port)
                if dst_c in pruned_crgs:
                    pass
                elif src_c in pruned_crgs:
                    res.dynamically_downgraded_hw_reqs.append(
                        {
                            "crg_inst": crg_inst_id,
                            "port": hw_port,
                            "dst_crg": dst_c,
                            "src_crg": src_c,
                        }
                    )
                else:
                    if not strip_internal_anchors:
                        res.crg_l2_cdc_lines.append(raw)
                continue

            if tag == "@crg_hw_req_cross_end":
                if cross_hdr is None:
                    raise ValueError(f"Unmatched @crg_hw_req_cross_end: {s}")
                dst_c, src_c, _hw_port = cross_hdr
                if (
                    dst_c not in pruned_crgs
                    and src_c not in pruned_crgs
                    and not strip_internal_anchors
                ):
                    res.crg_l2_cdc_lines.append(raw)
                cross_hdr = None
                continue

        # Regular content lines routed by active anchor state
        if in_shared_clk is not None:
            shared_buf.append(raw)
            continue

        if cross_hdr is not None:
            dst_c, src_c, _ = cross_hdr
            if dst_c not in pruned_crgs and src_c not in pruned_crgs:
                res.crg_l2_cdc_lines.append(raw)
            continue

        if inst_cid is not None:
            if inst_cid in pruned_crgs:
                continue
            if l2_brace_depth > 0:
                res.crg_l2_cdc_lines.append(raw)
                l2_brace_depth = max(0, l2_brace_depth + _brace_delta(s))
                continue
            if s.startswith("# 6."):
                in_l2_section = False
                res.crg_body_lines.append(raw)
                continue
            if _is_l2_start(s):
                in_l2_section = True
                res.crg_l2_cdc_lines.append(raw)
                l2_brace_depth = max(0, l2_brace_depth + _brace_delta(s))
                continue
            if in_l2_section:
                if _is_body_cmd(s):
                    in_l2_section = False
                    res.crg_body_lines.append(raw)
                else:
                    res.crg_l2_cdc_lines.append(raw)
                    if s and not s.startswith("#"):
                        l2_brace_depth = max(0, l2_brace_depth + _brace_delta(s))
                continue
            res.crg_body_lines.append(raw)
            continue

        # Outside all anchors (e.g., comments or standalone lines)
        if in_ext_depth > 0:
            res.crg_body_lines.append(raw)
        elif s.startswith("#"):
            # Skip CRG_ALL_CLKS export comments or keep harmless comments
            res.crg_body_lines.append(raw)

    if inst_cid is not None:
        raise ValueError(f"Unclosed @crg_inst_begin {inst_cid}")
    if in_ext_depth > 0:
        raise ValueError("Unclosed @crg_ext_root_begin")
    if in_shared_clk is not None:
        raise ValueError(f"Unclosed @crg_shared_root_begin {in_shared_clk}")
    if cross_hdr is not None:
        raise ValueError(f"Unclosed @crg_hw_req_cross_begin {cross_hdr}")

    return res


def prune_crg_dft_sdc(
    lines: list[str],
    pruned_crgs: set[str],
    *,
    dft_no_scan_en: bool = False,
    strip_internal_anchors: bool = True,
) -> list[str]:
    """Prune # @crg_inst_begin/end blocks for DFT case files and strip # @dft_scan_en if requested."""
    out: list[str] = []
    inst_cid: str | None = None

    for raw in lines:
        s = raw.strip()
        if s.startswith("# @crg_inst_begin"):
            parts = s.split()
            inst_cid = parts[2]
            if not strip_internal_anchors and inst_cid not in pruned_crgs:
                out.append(raw)
            continue
        if s.startswith("# @crg_inst_end"):
            if (
                not strip_internal_anchors
                and inst_cid is not None
                and inst_cid not in pruned_crgs
            ):
                out.append(raw)
            inst_cid = None
            continue
        if inst_cid is not None and inst_cid in pruned_crgs:
            continue
        if dft_no_scan_en and "# @dft_scan_en" in raw:
            continue
        out.append(raw)

    return out


def compute_pruned_clks(
    view: CrgViewSnapshot,
    pruned_crgs: set[str],
    pruned_shared_clks: set[str],
) -> set[str]:
    """Step 4: Exact dead clock set from CRG conservation equation."""
    dead: set[str] = set(pruned_shared_clks)
    for cid in pruned_crgs:
        dead.update(view.inst_clocks.get(cid, []))
    return dead


def check_etm_reverse_clocks(
    crg_manifest: UpstreamCrgManifest,
    pruned_crgs: set[str],
    active_macro_clocks: list[MacroClockSpec],
    etm_inst_ids: set[str],
    etm_partitions: list[str],
) -> list[LintIssue]:
    """Step 5: SOC-L13 ETM reverse clock-out static interception."""
    issues: list[LintIssue] = []
    if not pruned_crgs:
        return issues

    def _covered(src_cid: str, src_sig: str) -> bool:
        for mc in active_macro_clocks:
            if mc.clk_name in (src_sig, f"{src_cid}_{src_sig}"):
                return True
            if mc.rel_pin_or_port == src_sig:
                return True
            if (
                mc.cut_scope == "ETM_ONLY"
                and (
                    mc.inst_id in etm_inst_ids
                    or any(is_within(mc.abs_hier, ep) for ep in etm_partitions)
                )
                and (mc.rel_pin_or_port.endswith(src_sig) or src_sig in mc.clk_name)
            ):
                return True
        return False

    for cid in sorted(pruned_crgs):
        info = crg_manifest.crg_instances.get(cid)
        if info is None:
            continue
        for lk in info.drives_clocks:
            if lk.get("is_shared_root"):
                continue
            dst_crg = str(lk.get("dst_crg") or "")
            if not dst_crg or dst_crg in pruned_crgs:
                continue
            src_sig = str(lk.get("src_signal") or "")
            dst_sig = str(lk.get("dst_signal") or "")
            if not _covered(cid, src_sig):
                issues.append(
                    LintIssue(
                        "SOC-L13",
                        "ERROR",
                        f"ETM-pruned CRG '{cid}' drives surviving CRG '{dst_crg}' via ({src_sig} -> {dst_sig}) "
                        f"with no matching 3_Macro_Clocks boundary definition (add Cut_Scope=ETM_ONLY entry)",
                        f"{cid}->{dst_crg}",
                    )
                )
    return issues
