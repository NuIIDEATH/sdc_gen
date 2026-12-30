"""Unified 3-dialect (Synopsys / Cadence / Vivado) syntax factory per Spec §6.3."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DialectSpec:
    name: str
    emit_async_clock_group: bool
    opt_max_delay: str
    emit_async_hold_fp: bool
    filter_sync_in: str
    filter_seq: str
    sizeof: str
    ref_attr: str
    full_name_attr: str
    unmanaged_header: str

    def filter_ref_name(self, pattern: str) -> str:
        return f"{self.ref_attr} =~ {pattern}"

    def cell_subtree_expr(self, patterns: list[str], *, seq_only: bool = False) -> str:
        """Build a real-EDA-safe hierarchical cell query using full_name/NAME filter.

        In Cadence Tempus/Genus/Innovus (and IEEE SDC -hierarchical), `get_cells -hier "a/b/*"`
        matches local base names only and silently returns 0 cells. Filtering on full_name (or
        NAME in Vivado) matches all nested cells across Synopsys, Cadence, and Vivado.
        """
        if len(patterns) == 1:
            name_cond = f"{self.full_name_attr} =~ {patterns[0]}"
        else:
            name_cond = (
                "("
                + " || ".join(f"{self.full_name_attr} =~ {p}" for p in patterns)
                + ")"
            )
        fexpr = f"{name_cond} && {self.filter_seq}" if seq_only else name_cond
        return f'[get_cells -quiet -hier -filter "{fexpr}"]'

    def clk_expr(self, clks: list[str]) -> str:
        if len(clks) == 1:
            return f"[get_clocks {clks[0]}]"
        return "[get_clocks [list " + " ".join(clks) + "]]"

    def remove_ports_expr(self, base_expr: str, excl_ports: list[str]) -> str:
        if not excl_ports:
            return base_expr
        if self.name == "vivado":
            cond = " && ".join(f"NAME != {p}" for p in excl_ports)
            return f"[filter {base_expr} {{{cond}}}]"
        plist = " ".join(excl_ports)
        return f"[remove_from_collection {base_expr} [get_ports -quiet [list {plist}]]]"

    def guard_nonempty(
        self, var_name: str, body_lines: list[str], indent: str = ""
    ) -> list[str]:
        lines = [f"{indent}if {{[{self.sizeof} ${var_name}] > 0}} {{"]
        for bl in body_lines:
            lines.append(f"{indent}    {bl}" if bl else "")
        lines.append(f"{indent}}}")
        return lines

    def template_vars(self) -> dict[str, str]:
        return {
            "OPT_MAX_DELAY": self.opt_max_delay,
            "FILTER_SYNC_IN": self.filter_sync_in,
            "FILTER_SEQ": self.filter_seq,
            "FULL_NAME_ATTR": self.full_name_attr,
            "SIZEOF": self.sizeof,
        }


_SPECS: dict[str, DialectSpec] = {
    "synopsys": DialectSpec(
        name="synopsys",
        emit_async_clock_group=True,
        opt_max_delay="-ignore_clock_latency",
        emit_async_hold_fp=True,
        filter_sync_in="pin_direction == in && is_clock_pin == false",
        filter_seq="is_sequential == true",
        sizeof="sizeof_collection",
        ref_attr="ref_name",
        full_name_attr="full_name",
        unmanaged_header="",
    ),
    "cadence": DialectSpec(
        name="cadence",
        emit_async_clock_group=True,
        opt_max_delay="-ignore_clock_latency",
        emit_async_hold_fp=True,
        filter_sync_in="direction == in && is_clock == false",
        filter_seq="is_sequential == true",
        sizeof="sizeof_collection",
        ref_attr="ref_name",
        full_name_attr="full_name",
        unmanaged_header="",
    ),
    "vivado": DialectSpec(
        name="vivado",
        emit_async_clock_group=False,
        opt_max_delay="-datapath_only",
        emit_async_hold_fp=False,
        filter_sync_in="DIRECTION == IN && !IS_CLOCK",
        filter_seq="IS_SEQUENTIAL",
        sizeof="llength",
        ref_attr="REF_NAME",
        full_name_attr="NAME",
        unmanaged_header="# Load with: read_xdc -unmanaged <file>",
    ),
}


def get_dialect(name: str) -> DialectSpec:
    key = name.strip().lower()
    if key not in _SPECS:
        raise ValueError(
            f"Unsupported dialect '{name}' (expected one of {tuple(_SPECS.keys())})"
        )
    return _SPECS[key]
