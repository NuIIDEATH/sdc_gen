"""Pure Python compile-time ClockRelations 3-bucket solver (replaces legacy _SOLVER_TCL)."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import chain
from typing import Any

from .model import (
    ClockGroupRuleSpec,
    CrgViewSnapshot,
    MacroClockSpec,
    mode_in_scope,
    sanitize_ident,
)


@dataclass
class ClockRelations:
    """Exact 3-bucket async partition solver matching crg_tool's _ClockRelations."""

    domains: dict[str, str]
    explicit: set[frozenset[str]] = field(default_factory=set)
    exclusive: set[frozenset[str]] = field(default_factory=set)

    def is_same_clock_group(self, a: str, b: str) -> bool:
        if a not in self.domains or b not in self.domains:
            return False
        return (
            self.domains[a] == self.domains[b]
            and frozenset((a, b)) not in self.explicit
        )

    def is_exclusive_pair(self, a: str, b: str) -> bool:
        return frozenset((a, b)) in self.exclusive

    def async_sets(self, domain_groups: list[list[str]]):
        """Cover every async pair without cutting exclusive branches."""
        blocked = {
            clk
            for pair in self.exclusive
            if len(pair) == 2
            for a, b in [tuple(pair)]
            if a in self.domains
            and b in self.domains
            and self.domains[a] != self.domains[b]
            for clk in (a, b)
        }
        clean = [[clk for clk in dom if clk not in blocked] for dom in domain_groups]
        clean = [grp for grp in clean if grp]
        if len(clean) > 1:
            yield clean
        if blocked:
            remaining = list(chain.from_iterable(domain_groups))
            buckets: dict[tuple[str, ...], list[str]] = defaultdict(list)
            for grp in domain_groups:
                pending = [clk for clk in grp if clk in blocked]
                if not pending:
                    continue
                remaining = [clk for clk in remaining if clk not in pending]
                for clk in pending:
                    dst = tuple(
                        other
                        for other in remaining
                        if self.domains[clk] != self.domains[other]
                        and not self.is_exclusive_pair(clk, other)
                    )
                    if dst:
                        buckets[dst].append(clk)
            for dst, src in buckets.items():
                yield [src, list(dst)]
        for pair in sorted(sorted(p) for p in self.explicit - self.exclusive):
            if (
                len(pair) == 2
                and pair[0] in self.domains
                and pair[1] in self.domains
                and self.domains[pair[0]] == self.domains[pair[1]]
            ):
                yield [[pair[0]], [pair[1]]]


@dataclass
class SolvedClockRelations:
    relations: ClockRelations
    domain_to_clocks: dict[str, list[str]]
    clock_to_domain: dict[str, str]
    clock_periods_ns: dict[str, float]
    clock_sources: dict[str, dict[str, Any]]
    all_clocks: list[str]
    real_clocks: list[str]
    virtual_clocks: list[str]
    exclusive_groups: list[tuple[str, str, list[list[str]]]]  # (name, flag, branches)
    async_groups: list[tuple[str, list[list[str]]]]  # (name, groups)
    l1_async_pairs: list[tuple[list[str], list[str]]]  # (src_clks, dst_clks)


def _strip_dom(tok: str) -> str:
    t = tok.strip()
    return t[4:].strip() if t.startswith("dom:") else t


def _resolve_group_clocks(
    spec_str: str,
    domain_to_clocks: dict[str, list[str]],
    clock_to_domain: dict[str, str],
) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in re.split(r"[,;]", spec_str):
        tok = raw.strip()
        if not tok:
            continue
        if tok.startswith("dom:"):
            dom = tok[4:].strip()
            for c in domain_to_clocks.get(dom, []):
                if c not in seen:
                    seen.add(c)
                    out.append(c)
        elif tok in domain_to_clocks:
            for c in domain_to_clocks[tok]:
                if c not in seen:
                    seen.add(c)
                    out.append(c)
        elif tok in clock_to_domain and tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def solve_surviving_clock_relations(
    *,
    scope_name: str,
    mode_name: str,
    view: CrgViewSnapshot,
    pruned_clks: set[str],
    pruned_crgs: set[str],
    macro_clocks: list[MacroClockSpec],
    virtual_clocks_extra: list[tuple[str, float, str]],  # (clk_name, period_ns, domain)
    derived_io_clocks: list[tuple[str, float, str]],  # (clk_name, period_ns, domain)
    clock_group_rules: list[ClockGroupRuleSpec],
) -> SolvedClockRelations:
    """Prune dead clocks, merge macros/virtuals/derived I/O, apply 8_Clock_Groups, solve 3-bucket."""
    # 1. Start from surviving CRG domains & periods & sources
    domain_to_clocks: dict[str, list[str]] = {}
    clock_to_domain: dict[str, str] = {}
    clock_periods_ns: dict[str, float] = {}
    clock_sources: dict[str, dict[str, Any]] = {}
    virtual_set: set[str] = set()

    for dom, clist in view.domains.items():
        surv = [c for c in clist if c not in pruned_clks]
        if not surv:
            continue
        domain_to_clocks[dom] = list(dict.fromkeys(surv))
        for c in domain_to_clocks[dom]:
            clock_to_domain[c] = dom

    for clk, per in view.clock_periods_ns.items():
        if clk not in pruned_clks:
            clock_periods_ns[clk] = float(per)

    for clk, src in view.clock_sources.items():
        if clk in pruned_clks:
            continue
        s_copy = dict(src)
        if "targets" in s_copy and isinstance(s_copy["targets"], list):
            s_copy["targets"] = [
                t
                for t in s_copy["targets"]
                if not (
                    isinstance(t, dict) and str(t.get("crg_id") or "") in pruned_crgs
                )
            ]
        clock_sources[clk] = s_copy

    # 2. Merge surviving 3_Macro_Clocks
    for mc in macro_clocks:
        if not mode_in_scope(mode_name, mc.mode_scope):
            continue
        dom = mc.domain or f"dom_{sanitize_ident(mc.clk_name)}"
        domain_to_clocks.setdefault(dom, [])
        if mc.clk_name not in domain_to_clocks[dom]:
            domain_to_clocks[dom].append(mc.clk_name)
        clock_to_domain[mc.clk_name] = dom
        clock_periods_ns[mc.clk_name] = float(mc.period_ns)
        if mc.target_type == "VIRTUAL":
            virtual_set.add(mc.clk_name)

    # 3. Merge auto-created virtual clocks (vclk_*, vclk_async_io, etc.)
    for vclk, per, dom in virtual_clocks_extra:
        dom_name = dom or f"dom_{sanitize_ident(vclk)}"
        domain_to_clocks.setdefault(dom_name, [])
        if vclk not in domain_to_clocks[dom_name]:
            domain_to_clocks[dom_name].append(vclk)
        clock_to_domain[vclk] = dom_name
        clock_periods_ns[vclk] = float(per)
        virtual_set.add(vclk)

    # 4. Merge SYS_SYNC derived I/O clocks
    for dclk, per, dom in derived_io_clocks:
        dom_name = dom or f"dom_{sanitize_ident(dclk)}"
        domain_to_clocks.setdefault(dom_name, [])
        if dclk not in domain_to_clocks[dom_name]:
            domain_to_clocks[dom_name].append(dclk)
        clock_to_domain[dclk] = dom_name
        clock_periods_ns[dclk] = float(per)

    # 5. Apply SYNC_MERGE from 8_Clock_Groups first
    merge_map: dict[str, str] = {}
    active_cg_rules = [
        r for r in clock_group_rules if mode_in_scope(mode_name, r.mode_scope)
    ]
    for rule in active_cg_rules:
        if rule.relation != "SYNC_MERGE":
            continue
        dst_tok = _strip_dom(rule.group_a)
        dst_dom = (
            clock_to_domain.get(dst_tok, dst_tok)
            if dst_tok not in domain_to_clocks
            else dst_tok
        )
        if not dst_dom:
            continue
        for tok in re.split(r"[,;]", rule.group_b):
            src_tok = _strip_dom(tok)
            src_dom = (
                clock_to_domain.get(src_tok, src_tok)
                if src_tok not in domain_to_clocks
                else src_tok
            )
            if src_dom and src_dom != dst_dom:
                merge_map[src_dom] = dst_dom

    if merge_map:

        def _resolve_dom(d: str) -> str:
            seen: set[str] = set()
            cur = d
            while cur in merge_map and cur not in seen:
                seen.add(cur)
                cur = merge_map[cur]
            return cur

        merged_d2c: dict[str, list[str]] = {}
        for dom, clist in domain_to_clocks.items():
            canon = _resolve_dom(dom)
            merged_d2c.setdefault(canon, [])
            for c in clist:
                if c not in merged_d2c[canon]:
                    merged_d2c[canon].append(c)
                clock_to_domain[c] = canon
        domain_to_clocks = merged_d2c

    # 6. Collect surviving exclusive groups & explicit async pairs
    exclusive_groups: list[tuple[str, str, list[list[str]]]] = []
    exclusive_pairs: set[frozenset[str]] = set()
    explicit_async: set[frozenset[str]] = set()

    for idx, ep in enumerate(view.exclusive_pairs, 1):
        name = str(ep.get("name") or f"excl_{idx}")
        rel = str(ep.get("relation") or "logically_exclusive").lstrip("-")
        flag = f"-{rel}"
        raw_branches = ep.get("branches") or []
        surv_branches: list[list[str]] = []
        for br in raw_branches:
            b_clks = [
                str(c)
                for c in br
                if str(c) not in pruned_clks and str(c) in clock_to_domain
            ]
            if b_clks:
                surv_branches.append(list(dict.fromkeys(b_clks)))
        if len(surv_branches) >= 2:
            exclusive_groups.append((name, flag, surv_branches))
            for i in range(len(surv_branches)):
                for j in range(i + 1, len(surv_branches)):
                    for a in surv_branches[i]:
                        for b in surv_branches[j]:
                            exclusive_pairs.add(frozenset((a, b)))

    for pair in view.explicit_async_pairs:
        a, b = pair[0], pair[1]
        if a in pruned_clks or b in pruned_clks:
            continue
        if a in clock_to_domain and b in clock_to_domain:
            explicit_async.add(frozenset((a, b)))

    # Apply user PHYS_EXCL / LOG_EXCL / ASYNC from 8_Clock_Groups
    for rule in active_cg_rules:
        if rule.relation in ("PHYS_EXCL", "LOG_EXCL"):
            flag = (
                "-physically_exclusive"
                if rule.relation == "PHYS_EXCL"
                else "-logically_exclusive"
            )
            ga = _resolve_group_clocks(rule.group_a, domain_to_clocks, clock_to_domain)
            gb = _resolve_group_clocks(rule.group_b, domain_to_clocks, clock_to_domain)
            if ga and gb:
                rname = rule.rule_id or f"user_{rule.relation.lower()}"
                exclusive_groups.append((rname, flag, [ga, gb]))
                for a in ga:
                    for b in gb:
                        exclusive_pairs.add(frozenset((a, b)))
        elif rule.relation == "ASYNC":
            ga = _resolve_group_clocks(rule.group_a, domain_to_clocks, clock_to_domain)
            gb = _resolve_group_clocks(rule.group_b, domain_to_clocks, clock_to_domain)
            for a in ga:
                for b in gb:
                    if a != b:
                        explicit_async.add(frozenset((a, b)))

    # 7. Solve 3-bucket async clock groups
    rel = ClockRelations(
        domains=dict(clock_to_domain),
        explicit=explicit_async,
        exclusive=exclusive_pairs,
    )
    dom_lists = [clist for clist in domain_to_clocks.values() if clist]
    async_groups: list[tuple[str, list[list[str]]]] = []
    for idx, grp_set in enumerate(rel.async_sets(dom_lists), 1):
        gname = (
            f"grp_{sanitize_ident(scope_name)}_async"
            if idx == 1
            else f"grp_{sanitize_ident(scope_name)}_async_{idx}"
        )
        async_groups.append((gname, grp_set))

    # 8. Build bidirectional Layer 1 pairs (covering all non-exclusive async pairs)
    l1_async_pairs: list[tuple[list[str], list[str]]] = []
    for _gname, grp_set in async_groups:
        for i in range(len(grp_set)):
            for j in range(i + 1, len(grp_set)):
                src_g = grp_set[i]
                dst_g = grp_set[j]
                if src_g and dst_g:
                    l1_async_pairs.append((src_g, dst_g))

    all_clocks = list(dict.fromkeys(clock_to_domain.keys()))
    virtual_clocks = [c for c in all_clocks if c in virtual_set]
    real_clocks = [c for c in all_clocks if c not in virtual_set]

    return SolvedClockRelations(
        relations=rel,
        domain_to_clocks=domain_to_clocks,
        clock_to_domain=clock_to_domain,
        clock_periods_ns=clock_periods_ns,
        clock_sources=clock_sources,
        all_clocks=all_clocks,
        real_clocks=real_clocks,
        virtual_clocks=virtual_clocks,
        exclusive_groups=exclusive_groups,
        async_groups=async_groups,
        l1_async_pairs=l1_async_pairs,
    )
