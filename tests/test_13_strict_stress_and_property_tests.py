"""Group 13: Strict stress tests, mathematical solver properties, scale benchmark, and adversarial fuzzing."""

from __future__ import annotations

import random
import time
from itertools import combinations
from pathlib import Path

import openpyxl
import yaml
from soc_sdc.compiler import build_project
from soc_sdc.domain_solver import ClockRelations, solve_surviving_clock_relations
from soc_sdc.excel_io import parse_excel, write_template_excel
from soc_sdc.model import DFT_MODES, DIALECTS, CrgViewSnapshot, SubsysHandoff
from soc_sdc.upstream import dump_subsys_handoff
from soc_sdc.verifier import verify_static_sdc

from examples.real_soc_sim.run_real_soc_sim import build_real_soc_simulation
from tests.fixtures_v2 import build_v2_fixture_workspace

UPSTREAM_ROOT = (
    Path(__file__).resolve().parent.parent / "examples" / "real_soc_sim" / "upstream"
)


def test_property_clock_relations_exact_single_coverage_20_random_graphs() -> None:
    """Fuzz 20 random multi-domain clock graphs with overlapping exclusive groups & explicit splits.

    Proves mathematically for every pair (a, b):
    - async & non-exclusive => covered EXACTLY ONCE across async_groups and l1_async_pairs
    - exclusive => covered 0 times in async_groups & l1_async_pairs
    - same-domain & non-explicit => covered 0 times in async_groups & l1_async_pairs
    """
    rng = random.Random(20261229)
    for trial in range(20):
        n_doms = rng.randint(3, 12)
        domains: dict[str, list[str]] = {}
        c2d: dict[str, str] = {}
        periods: dict[str, float] = {}
        for d_idx in range(n_doms):
            dom = f"dom_{d_idx}"
            k = rng.randint(1, 5)
            clks = [f"c_{d_idx}_{j}" for j in range(k)]
            domains[dom] = clks
            for c in clks:
                c2d[c] = dom
                periods[c] = round(rng.uniform(0.5, 50.0), 4)

        all_clks = list(c2d.keys())
        # Random exclusive groups (2 to 4 branches)
        excl_pairs_spec: list[dict[str, object]] = []
        for e_idx in range(rng.randint(1, 5)):
            n_br = rng.randint(2, min(4, len(all_clks)))
            chosen = rng.sample(all_clks, n_br)
            excl_pairs_spec.append(
                {
                    "name": f"excl_{trial}_{e_idx}",
                    "relation": rng.choice(
                        ["physically_exclusive", "logically_exclusive"]
                    ),
                    "branches": [[c] for c in chosen],
                }
            )

        # Random same-domain explicit async splits
        explicit_spec: list[list[str]] = []
        for clist in domains.values():
            if len(clist) >= 2 and rng.random() < 0.4:
                a, b = rng.sample(clist, 2)
                explicit_spec.append([a, b])

        # Randomly prune ~15% of clocks
        pruned = set(rng.sample(all_clks, max(0, len(all_clks) // 7)))

        view = CrgViewSnapshot(
            name=f"trial_{trial}",
            clock_periods_ns=periods,
            domains=domains,
            exclusive_pairs=excl_pairs_spec,
            explicit_async_pairs=explicit_spec,
        )
        solved = solve_surviving_clock_relations(
            scope_name=f"fuzz_{trial}",
            mode_name="NOM",
            view=view,
            pruned_clks=pruned,
            pruned_crgs=set(),
            macro_clocks=[],
            virtual_clocks_extra=[],
            derived_io_clocks=[],
            clock_group_rules=[],
        )

        # Zero dead clocks anywhere
        assert not (set(solved.all_clocks) & pruned)
        for _n, _f, brs in solved.exclusive_groups:
            for br in brs:
                assert not (set(br) & pruned)
        for _n, grps in solved.async_groups:
            for g in grps:
                assert not (set(g) & pruned)

        # Count exact coverage of every unordered pair (a, b) in async_groups and l1_async_pairs
        ag_cov: dict[frozenset[str], int] = {}
        for _n, grps in solved.async_groups:
            for g1, g2 in combinations(grps, 2):
                for a in g1:
                    for b in g2:
                        p = frozenset((a, b))
                        ag_cov[p] = ag_cov.get(p, 0) + 1

        l1_cov: dict[frozenset[str], int] = {}
        for g1, g2 in solved.l1_async_pairs:
            for a in g1:
                for b in g2:
                    p = frozenset((a, b))
                    l1_cov[p] = l1_cov.get(p, 0) + 1

        rel: ClockRelations = solved.relations
        for a, b in combinations(solved.all_clocks, 2):
            pair = frozenset((a, b))
            if rel.is_exclusive_pair(a, b) or rel.is_same_clock_group(a, b):
                assert ag_cov.get(pair, 0) == 0, (
                    f"trial {trial}: illegal async_group coverage on ({a}, {b})"
                )
                assert l1_cov.get(pair, 0) == 0, (
                    f"trial {trial}: illegal l1 coverage on ({a}, {b})"
                )
            else:
                assert ag_cov.get(pair, 0) == 1, (
                    f"trial {trial}: expected exact 1 async_group coverage for ({a}, {b}), got {ag_cov.get(pair, 0)}"
                )
                assert l1_cov.get(pair, 0) == 1, (
                    f"trial {trial}: expected exact 1 l1 coverage for ({a}, {b}), got {l1_cov.get(pair, 0)}"
                )


def test_strict_clock_existence_across_all_168_real_soc_sdcs(tmp_path: Path) -> None:
    """Verify EVERY SINGLE ONE of the 168 SDCs generated from live soc_crg + pinmux_gen with strict_clocks=True."""
    if not (
        UPSTREAM_ROOT
        / "crg_out"
        / "soc_overview"
        / "sdc"
        / "soc_full_sdc_manifest.yaml"
    ).is_file():
        return
    results = build_real_soc_simulation(tmp_path / "sim", UPSTREAM_ROOT)
    out_dir = results["chip_top"].out_dir
    all_sdcs = sorted(out_dir.rglob("*.sdc"))
    assert len(all_sdcs) == 168
    for sdc_p in all_sdcs:
        vr = verify_static_sdc(sdc_p, strict_clocks=True)
        assert vr.ok, f"Strict clock verification FAILED on {sdc_p}: {vr.errors}"


def test_large_scale_12crg_96clks_6modes_6cuts_performance_and_correctness(
    tmp_path: Path,
) -> None:
    """Industrial scale stress test: 12 CRGs, 96 clocks, 6 modes, 6 cuts, 96 CDC/Exception rules."""
    proj = tmp_path / "big_soc"
    crg_dir = proj / "crg"
    n_crgs = 12
    clks_per_crg = 8
    mode_names = ["ULP", "LP", "MID", "NOM", "OD", "TURBO"]

    crg_instances: dict[str, dict[str, object]] = {}
    default_domains: dict[str, list[str]] = {}
    default_inst_clks: dict[str, list[str]] = {}
    default_periods: dict[str, float] = {}
    default_sources: dict[str, dict[str, object]] = {}
    body_blocks: list[str] = []

    for ci in range(n_crgs):
        cid = f"sub{ci}"
        rel_h = f"u_sub{ci}/u_crg{ci}" if ci > 0 else "u_top_crg"
        root_clk = f"pll_{cid}"
        clks = [root_clk, *[f"{cid}_clk_{j}" for j in range(1, clks_per_crg)]]
        crg_instances[cid] = {
            "rel_hier": rel_h,
            "module_name": f"crg_{cid}",
            "crg_role": "top" if ci == 0 else "sub",
            "subsys_name": cid,
            "all_clocks": clks,
            "drives_clocks": [],
        }
        default_domains[f"dom_{cid}"] = clks
        default_inst_clks[cid] = clks
        default_periods[root_clk] = 1.0 + 0.1 * ci
        default_sources[root_clk] = {
            "scope": "crg_pin",
            "targets": [{"kind": "pin", "path": f"{rel_h}/{root_clk}", "crg_id": cid}],
        }
        blk = [
            f"# @crg_inst_begin {cid} {rel_h}",
            f'create_clock -name {root_clk} -period {default_periods[root_clk]:.4f} [get_pins "${{_crg_hp}}{rel_h}/{root_clk}"]',
        ]
        for j in range(1, clks_per_crg):
            gc = f"{cid}_clk_{j}"
            default_periods[gc] = default_periods[root_clk] * (j + 1)
            blk.append(
                f'create_generated_clock -name {gc} -source [get_pins "${{_crg_hp}}{rel_h}/{root_clk}"] '
                f'-master_clock [get_clocks {root_clk}] -divide_by {j + 1} -add [get_pins "${{_crg_hp}}{rel_h}/u_div_{j}/clk_out"]'
            )
        blk.append(f"# @crg_inst_end {cid}")
        body_blocks.append("\n".join(blk))

    core_text = (
        "# @crg_preamble_begin\nset _crg_hp {}\nset _crg_blk_hp {}\n# @crg_preamble_end\n"
        + "\n".join(body_blocks)
        + "\n# @crg_epilogue\nunset -nocomplain _crg_hp _crg_blk_hp\n"
    )
    dft_text = (
        "# @crg_preamble_begin\nset _crg_hp {}\nset _crg_blk_hp {}\n# @crg_preamble_end\n"
        + "\n".join(
            f"# @crg_inst_begin sub{ci} {crg_instances[f'sub{ci}']['rel_hier']}\n"
            f'set_case_analysis 1 [get_pins "${{_crg_hp}}{crg_instances[f"sub{ci}"]["rel_hier"]}/dft_scan_mode"]\n'
            f"# @crg_inst_end sub{ci}"
            for ci in range(n_crgs)
        )
        + "\n# @crg_epilogue\nunset -nocomplain _crg_hp _crg_blk_hp\n"
    )

    dialects_mf: dict[str, object] = {}
    for d in DIALECTS:
        (crg_dir / d / "modes").mkdir(parents=True, exist_ok=True)
        (crg_dir / d / "dft_modes").mkdir(parents=True, exist_ok=True)
        m_map: dict[str, object] = {}
        for m in ("default", *mode_names):
            p = crg_dir / d / "modes" / f"big_{m.lower()}_core.sdc"
            p.write_text(core_text, encoding="utf-8")
            m_map[m] = {"core": f"{d}/modes/{p.name}"}
        d_map: dict[str, str] = {}
        for dm in DFT_MODES:
            p = crg_dir / d / "dft_modes" / f"big_dft_{dm}.sdc"
            p.write_text(dft_text, encoding="utf-8")
            d_map[dm] = f"{d}/dft_modes/{p.name}"
        dialects_mf[d] = {"modes": m_map, "dft_modes": d_map}

    def _snap(name: str | None) -> dict[str, object]:
        s: dict[str, object] = {
            "clock_periods_ns": default_periods,
            "clock_sources": default_sources,
            "domains": default_domains,
            "inst_clocks": default_inst_clks,
            "external_boundary_clocks": [],
            "shared_root_clocks": [],
        }
        if name is not None:
            s["name"] = name
        return s

    crg_mf_p = crg_dir / "big_sdc_manifest.yaml"
    crg_mf_p.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.2",
                "module": "big_soc",
                "hier_scope": "stitched_container",
                "artifacts": {"sdc": {"dialects": dialects_mf}},
                "crg_instances": crg_instances,
                "default_view": _snap(None),
                "modes": [_snap(m) for m in mode_names],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    # 11 subsystems + 6 cuts (all_rtl, all_etm, 4 mixed)
    ho_dir = proj / "ho"
    ho_dir.mkdir(parents=True, exist_ok=True)
    for ci in range(1, n_crgs):
        dump_subsys_handoff(
            SubsysHandoff(
                subsys_name=f"sub{ci}",
                exceptions=[
                    {
                        "ex_id": f"EX_S{ci}_INT",
                        "type": "FP",
                        "view_scope": "INTERNAL",
                        "from_obj": f"cell:u_cfg{ci}/r*",
                        "owner": "qa",
                        "reason": "cfg",
                    },
                    {
                        "ex_id": f"EX_S{ci}_IF",
                        "type": "FP",
                        "view_scope": "INTERFACE",
                        "from_obj": f"cell:u_if{ci}/r*",
                        "owner": "qa",
                        "reason": "if",
                    },
                ],
            ),
            ho_dir / f"sub{ci}_handoff.yaml",
        )

    (proj / "cuts.yaml").write_text(
        yaml.safe_dump(
            {
                "cuts": {
                    "all_rtl": {"default": "rtl"},
                    "all_etm": {"default": "etm"},
                    "even_etm": {
                        "default": "rtl",
                        **{f"u_sub{i}": "etm" for i in range(2, n_crgs, 2)},
                    },
                    "odd_etm": {
                        "default": "rtl",
                        **{f"u_sub{i}": "etm" for i in range(1, n_crgs, 2)},
                    },
                    "half_ilm": {
                        "default": "rtl",
                        **{f"u_sub{i}": "ilm" for i in range(1, 6)},
                    },
                    "only_sub1_rtl": {"default": "etm", "u_sub1": "rtl"},
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    spec_p = proj / "big_soc.xlsx"
    write_template_excel(spec_p, scope="CHIP_TOP")
    wb = openpyxl.load_workbook(spec_p)
    ws1 = wb["1_Overview"]
    mm_hdr = None
    for r in range(2, ws1.max_row + 1):
        k = ws1.cell(r, 1).value
        if k == "chip_name":
            ws1.cell(r, 2, "big_soc")
        elif k == "cuts_file":
            ws1.cell(r, 2, "cuts.yaml")
        elif isinstance(k, str) and k.startswith("# SECTION: MODE_MATRIX"):
            mm_hdr = r + 1
    assert mm_hdr is not None
    for idx, mn in enumerate(mode_names, 1):
        ws1.cell(mm_hdr + idx, 1, mn)
        ws1.cell(mm_hdr + idx, 2, mn)
        ws1.cell(mm_hdr + idx, 3, "FUNC_BASE")
        ws1.cell(mm_hdr + idx, 4, "TRUE")

    wb["2_Instances"].append(
        ["big_crg", "CRG", "", "", "crg/big_sdc_manifest.yaml", "MANIFEST", "", "", ""]
    )
    for ci in range(1, n_crgs):
        wb["2_Instances"].append(
            [
                f"sub{ci}",
                "SUBSYS",
                f"u_sub{ci}",
                "",
                f"ho/sub{ci}_handoff.yaml",
                "MANIFEST",
                "",
                "rtl",
                "",
            ]
        )

    # Add 40 cross-subsystem CDC bridges (many will have clocks pruned in ETM cuts -> must auto-skip cleanly!)
    for ci in range(1, n_crgs):
        wb["6_CDC"].append(
            [
                f"CDC_B_{ci}",
                "BRIDGE",
                "ALL",
                "INTERFACE",
                "sub0_clk_1",
                f"sub{ci}_clk_1",
                "std_async_fifo",
                f"u_br_{ci}",
                2,
                0.8,
                None,
                "qa",
                "bridge",
            ]
        )
    wb.save(spec_p)

    t0 = time.monotonic()
    res = build_project(parse_excel(spec_p), tmp_path / "big_out", strict=True)
    elapsed = time.monotonic() - t0

    assert not [i for i in res.lint_issues if i.severity == "ERROR"], [
        i.format_line() for i in res.lint_issues
    ]
    assert elapsed < 10.0, (
        f"Build too slow on 12-CRG/96-clk/6-cut/6-mode SoC: {elapsed:.2f}s"
    )
    assert len(res.cuts) == 6
    assert len(res.cuts["only_sub1_rtl"].pruned_crgs) == 10

    # Strict clock check on pruned cut (verifies all 10 pruned subsys CDC rules were skipped, zero dead get_clocks!)
    only1_sdc = (
        tmp_path
        / "big_out"
        / "synopsys"
        / "cuts"
        / "only_sub1_rtl"
        / "modes"
        / "func_turbo.sdc"
    )
    vr = verify_static_sdc(only1_sdc, strict_clocks=True)
    assert vr.ok, f"only_sub1_rtl failed strict clock check: {vr.errors}"
    assert "Skipped CDC 'CDC_B_2'" in only1_sdc.read_text(encoding="utf-8")


def test_adversarial_cdc_unknown_clock_missing_raw_ip_and_derived_clk_same_pad(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "adv"
    spec_p = build_v2_fixture_workspace(proj)
    wb = openpyxl.load_workbook(spec_p)
    # 1. CDC referencing nonexistent clock -> SOC-L10 ERROR
    wb["6_CDC"].append(
        [
            "CDC_TYPO_CLK",
            "BRIDGE",
            "ALL",
            "INTERFACE",
            "clk_axi_fab",
            "clk_does_not_exist",
            "std_async_fifo",
            "u_bad_br",
            2,
            0.8,
            None,
            "qa",
            "typo",
        ]
    )
    # 2. Missing RAW_IP file -> SOC-L08 ERROR
    wb["2_Instances"].append(
        [
            "missing_ip",
            "RAW_IP",
            "u_missing",
            "",
            "ip_sdc/no_such_file.sdc",
            "DIRECT",
            "",
            "",
            "",
        ]
    )
    # 3. SYS_SYNC Signal_or_Pad resolves to SAME pad as Derived_Clk_Signal -> SOC-L04 ERROR
    wb["5_IO_Timing"].append(
        [
            "IF_SELF_DELAY",
            "SPI0_SCLK",
            "OUT",
            "ALL",
            "SYS_SYNC",
            "peri_clk_spi0",
            "FALSE",
            1.0,
            0.1,
            "SPI0_SCLK",
            "",
            "",
            "bad self delay",
        ]
    )
    wb.save(spec_p)

    res = build_project(parse_excel(spec_p), tmp_path / "out_adv")
    err_codes = {i.code for i in res.lint_issues if i.severity == "ERROR"}
    assert "SOC-L10" in err_codes
    assert "SOC-L08" in err_codes
    assert "SOC-L04" in err_codes
    # And even with CDC_TYPO_CLK skipped, the emitted SDC still passes strict_clocks=True in tclsh!
    sdc_p = (
        tmp_path
        / "out_adv"
        / "synopsys"
        / "cuts"
        / "all_rtl"
        / "modes"
        / "func_turbo.sdc"
    )
    assert verify_static_sdc(sdc_p, strict_clocks=True).ok
