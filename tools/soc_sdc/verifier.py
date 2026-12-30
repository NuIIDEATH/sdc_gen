"""Lightweight tclsh safe-interpreter verifier for pure static SDCs & audit scripts."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class VerifyResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    propagated_clocks: list[str] = field(default_factory=list)
    output: str = ""


_HARNESS_TCL = r"""
set mode_arg [lindex $argv 0]
set script_path [lindex $argv 1]
set clock_list_path [lindex $argv 2]
set mock_empty_pat [lindex $argv 3]
set dialect_arg [lindex $argv 4]

proc _read_file {p} {
    set fh [open $p r]
    set data [read $fh]
    close $fh
    return $data
}

set _safe [interp create -safe]
proc _host_puts {args} {
    puts [lindex $args end]
}
interp alias $_safe puts {} _host_puts

interp eval $_safe {
    set ::_clks {}
    set ::_propagated {}
    set ::_errors {}
    set ::_check_clks 0
    set ::_dialect ""
    set ::synopsys_program_name pt_shell
    set ::_mock_empty_pat ""

    proc current_design {} { return "MOCK_TOP" }
    proc all_inputs {} { return [list in_a in_b] }
    proc all_outputs {} { return [list out_a out_b] }
    proc all_clocks {} { return $::_clks }
    proc get_ports {args} { return [lindex $args end] }
    proc get_pins {args} {
        set fidx [lsearch -exact $args "-filter"]
        if {$fidx >= 0 && $::_dialect ne ""} {
            set fexpr [lindex $args [expr {$fidx + 1}]]
            if {$::_dialect eq "synopsys"} {
                if {[regexp {\ydirection\s*==} $fexpr] || [regexp {\yis_clock\s*==} $fexpr]} {
                    error "get_pins -filter invalid for Synopsys (use pin_direction/is_clock_pin): $fexpr"
                }
            } elseif {$::_dialect eq "cadence"} {
                if {[regexp {\ypin_direction\y} $fexpr] || [regexp {\yis_clock_pin\y} $fexpr]} {
                    error "get_pins -filter invalid for Cadence TIM-234 (use direction/is_clock): $fexpr"
                }
            } elseif {$::_dialect eq "vivado"} {
                if {[regexp {\y(?:pin_direction|direction|is_clock_pin|is_clock)\y} $fexpr]} {
                    error "get_pins -filter invalid for Vivado (use DIRECTION/IS_CLOCK): $fexpr"
                }
            }
        }
        set pat [lindex $args end]
        if {$::_mock_empty_pat ne "" && [string match "*$::_mock_empty_pat*" $pat]} {
            return {}
        }
        return [list "pin:$pat"]
    }
    proc get_cells {args} {
        set has_hier 0
        set pos_args {}
        set skip_next ""
        set filter_expr ""
        foreach a $args {
            if {$skip_next ne ""} {
                if {$skip_next eq "-filter"} { set filter_expr $a }
                set skip_next ""
                continue
            }
            if {$a eq "-hier" || $a eq "-hierarchical"} {
                set has_hier 1
                continue
            }
            if {$a eq "-filter" || $a eq "-of_objects"} {
                set skip_next $a
                continue
            }
            if {[string match "-*" $a]} {
                continue
            }
            lappend pos_args $a
        }
        if {$has_hier && [llength $pos_args] > 0} {
            foreach pa $pos_args {
                foreach elem $pa {
                    if {[string first "/" $elem] >= 0} {
                        error "get_cells -hier: slash-delimited hierarchical pattern '$elem' fails in Cadence Tempus; omit -hier or use -filter full_name =~ ..."
                    }
                }
            }
        }
        set pat [lindex $args end]
        if {$::_mock_empty_pat ne ""} {
            if {[string match "*$::_mock_empty_pat*" $pat] || [string match "*$::_mock_empty_pat*" $filter_expr]} {
                return {}
            }
        }
        return [list "cell:$pat"]
    }
    proc get_nets {args} { return [list "net:[lindex $args end]"] }
    proc get_clocks {args} {
        set tgt [lindex $args end]
        if {$::_check_clks} {
            foreach c $tgt {
                if {[lsearch -exact $::_clks $c] < 0} {
                    error "get_clocks: clock '$c' not defined (known: $::_clks)"
                }
            }
        }
        return $tgt
    }
    proc sizeof_collection {col} { return [llength $col] }
    proc remove_from_collection {a b} {
        set out {}
        foreach x $a {
            if {[lsearch -exact $b $x] < 0} { lappend out $x }
        }
        return $out
    }
    proc add_to_collection {a b} { return [concat $a $b] }
    proc filter {col args} { return $col }
    proc create_clock {args} {
        set idx [lsearch -exact $args "-name"]
        if {$idx >= 0} {
            set n [lindex $args [expr {$idx + 1}]]
            if {[lsearch -exact $::_clks $n] < 0} { lappend ::_clks $n }
        }
    }
    proc create_generated_clock {args} {
        if {[lsearch -exact $args "-master_clock"] >= 0 && [lsearch -exact $args "-add"] < 0} {
            error "create_generated_clock: -master_clock requires -add (SDC-204 / TCLCMD-394): $args"
        }
        set idx [lsearch -exact $args "-name"]
        if {$idx >= 0} {
            set n [lindex $args [expr {$idx + 1}]]
            if {[lsearch -exact $::_clks $n] < 0} { lappend ::_clks $n }
        }
    }
    proc set_clock_groups {args} {}
    proc set_max_delay {args} {}
    proc set_min_delay {args} {}
    proc set_false_path {args} {}
    proc set_multicycle_path {args} {}
    proc set_case_analysis {args} {}
    proc set_clock_sense {args} {}
    proc set_sense {args} {}
    proc set_input_delay {args} {}
    proc set_output_delay {args} {}
    proc set_clock_latency {args} {}
    proc set_clock_transition {args} {}
    proc set_propagated_clock {args} {
        set tgt [lindex $args end]
        foreach c $tgt { lappend ::_propagated $c }
    }
    proc report_exceptions {args} { puts "REPORT_EXCEPTIONS $args" }
    proc check_timing {args} { puts "CHECK_TIMING $args" }
}

if {$mode_arg eq "verify_strict_clks"} {
    interp eval $_safe {set ::_check_clks 1}
}

if {$mock_empty_pat ne ""} {
    interp eval $_safe [list set ::_mock_empty_pat $mock_empty_pat]
}

if {$dialect_arg ne ""} {
    interp eval $_safe [list set ::_dialect $dialect_arg]
}

if {$clock_list_path ne "" && [file exists $clock_list_path]} {
    set cl_code [_read_file $clock_list_path]
    if {[catch {interp eval $_safe $cl_code} err]} {
        puts stderr "ERROR clock_list: $err"
        exit 2
    }
}

set code [_read_file $script_path]
if {[catch {interp eval $_safe $code} err]} {
    puts stderr "ERROR script: $err"
    exit 1
}

set prop [interp eval $_safe {set ::_propagated}]
puts "PROPAGATED_CLKS: $prop"
interp delete $_safe
exit 0
"""


def _infer_dialect_from_path(script_path: Path) -> str:
    for part in reversed(script_path.parts):
        low = part.lower()
        if low in ("synopsys", "cadence", "vivado"):
            return low
    return ""


def _run_tclsh(
    script_path: Path,
    *,
    clock_list_path: Path | None = None,
    mock_empty_pat: str = "",
    strict_clocks: bool = False,
    dialect: str | None = None,
) -> VerifyResult:
    tclsh = shutil.which("tclsh")
    if tclsh is None:
        return VerifyResult(ok=False, errors=["tclsh not found on PATH"])
    mode = "verify_strict_clks" if strict_clocks else "verify"
    eff_dialect = (
        dialect.strip().lower() if dialect else _infer_dialect_from_path(script_path)
    )
    with tempfile.NamedTemporaryFile(
        "w", suffix=".tcl", encoding="utf-8", delete=True
    ) as tf:
        tf.write(_HARNESS_TCL)
        tf.flush()
        proc = subprocess.run(
            [
                tclsh,
                tf.name,
                mode,
                str(script_path),
                str(clock_list_path) if clock_list_path else "",
                mock_empty_pat,
                eff_dialect,
            ],
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
    prop: list[str] = []
    for line in proc.stdout.splitlines():
        if line.startswith("PROPAGATED_CLKS:"):
            rest = line.split(":", 1)[1].strip()
            prop = rest.split() if rest else []
    errors = []
    if proc.returncode != 0:
        errors.append((proc.stderr or proc.stdout).strip())
    return VerifyResult(
        ok=(proc.returncode == 0),
        errors=errors,
        propagated_clocks=prop,
        output=(proc.stdout + proc.stderr).strip(),
    )


def verify_static_sdc(
    sdc_path: Path,
    *,
    strict_clocks: bool = True,
    dialect: str | None = None,
) -> VerifyResult:
    """Verify a static functional or DFT SDC file in a safe tclsh interpreter.

    When strict_clocks=True (default), every [get_clocks <c>] reference must match
    a clock previously created via create_clock / create_generated_clock.
    When dialect is specified (or inferred from sdc_path), get_pins -filter attributes
    are validated against Synopsys (pin_direction/is_clock_pin), Cadence (direction/is_clock),
    and Vivado (DIRECTION/IS_CLOCK).
    """
    return _run_tclsh(
        Path(sdc_path).resolve(), strict_clocks=strict_clocks, dialect=dialect
    )


def verify_physical_stage(stage_path: Path, clock_list_path: Path) -> VerifyResult:
    """Verify physical/stage_*.tcl with a generated clock_list and capture propagated clocks."""
    return _run_tclsh(
        Path(stage_path).resolve(), clock_list_path=Path(clock_list_path).resolve()
    )


def verify_audit_self_check(
    audit_script_path: Path,
    *,
    missing_pattern: str = "",
) -> VerifyResult:
    """Run audit/pt_tempus_self_check_*.tcl against a mock netlist (optionally dropping 1 pattern)."""
    return _run_tclsh(Path(audit_script_path).resolve(), mock_empty_pat=missing_pattern)
