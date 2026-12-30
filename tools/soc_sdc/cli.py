"""CLI entry point for soc_sdc v2.0 (init-template / build / lint / import-raw-sdc)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .compiler import build_project
from .excel_io import parse_excel, write_template_excel
from .raw_importer import import_raw_sdc
from .text_rules import write_scaffold_files


def _parse_cut_args(raw_cuts: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in raw_cuts or []:
        if "=" not in item:
            raise ValueError(
                f"Invalid --cut argument '{item}' (expected <hier>=<rtl|ilm|etm>)"
            )
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip().lower()
    return out


def _cmd_init_template(args: argparse.Namespace) -> int:
    out_path = Path(args.output).resolve()
    scope = args.scope.upper()
    write_template_excel(out_path, scope=scope)
    scaffolds = write_scaffold_files(out_path, scope=scope)
    print(f"Created template: {out_path}")
    for s in scaffolds:
        print(f"Created scaffold: {s}")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    spec = parse_excel(Path(args.spec))
    cli_cuts = _parse_cut_args(args.cut)
    res = build_project(
        spec,
        Path(args.output),
        strict=args.strict,
        cli_cut_name=args.cut_name,
        cli_cuts=cli_cuts,
    )
    errors = [i for i in res.lint_issues if i.severity == "ERROR"]
    for issue in res.lint_issues:
        print(issue.format_line())
    print(f"Built manifest: {res.manifest_path}")
    if res.handoff_path is not None:
        print(f"Built handoff:  {res.handoff_path}")
    print(f"Audit report:   {res.audit_report_path}")
    return 1 if errors else 0


def _cmd_lint(args: argparse.Namespace) -> int:
    import tempfile

    spec = parse_excel(Path(args.spec))
    cli_cuts = _parse_cut_args(args.cut)
    with tempfile.TemporaryDirectory(prefix="soc_sdc_lint_") as td:
        res = build_project(
            spec,
            Path(td),
            strict=args.strict,
            cli_cut_name=args.cut_name,
            cli_cuts=cli_cuts,
        )
    errors = [i for i in res.lint_issues if i.severity == "ERROR"]
    for issue in res.lint_issues:
        print(issue.format_line())
    print(
        f"Lint summary: {len(errors)} ERROR, "
        f"{sum(1 for i in res.lint_issues if i.severity == 'WARN')} WARN, "
        f"{sum(1 for i in res.lint_issues if i.severity == 'INFO')} INFO"
    )
    return 1 if errors else 0


def _cmd_import_raw_sdc(args: argparse.Namespace) -> int:
    out_path = Path(args.output)
    _text, fixmes = import_raw_sdc(Path(args.src), args.hier, out_path=out_path)
    print(f"Converted raw SDC: {out_path} ({fixmes} FIXME_REVIEW marker(s))")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="soc_sdc",
        description=f"soc_sdc v{__version__} — Compile-time Static Multi-Dialect SoC SDC Compiler",
    )
    parser.add_argument("--version", action="version", version=f"soc_sdc {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init-template", help="Create 8-sheet Excel template & text rule scaffolds"
    )
    p_init.add_argument(
        "--scope",
        choices=["chip_top", "subsys", "CHIP_TOP", "SUBSYS"],
        default="chip_top",
    )
    p_init.add_argument("-o", "--output", required=True, help="Output .xlsx path")
    p_init.set_defaults(func=_cmd_init_template)

    p_build = sub.add_parser(
        "build", help="Compile 3-dialect static SDC package across cuts & modes"
    )
    p_build.add_argument("spec", help="Input 8-sheet spec.xlsx")
    p_build.add_argument("-o", "--output", required=True, help="Output directory")
    p_build.add_argument(
        "--strict",
        action="store_true",
        help="Escalate WARN rules (SOC-L06/L07) to ERROR",
    )
    p_build.add_argument("--cut-name", default=None, help="Ad-hoc CLI cut profile name")
    p_build.add_argument(
        "--cut",
        action="append",
        default=[],
        help="Ad-hoc override <hier>=<rtl|ilm|etm>",
    )
    p_build.set_defaults(func=_cmd_build)

    p_lint = sub.add_parser("lint", help="Run SOC-L01..SOC-L15 static signoff checks")
    p_lint.add_argument("spec", help="Input 8-sheet spec.xlsx")
    p_lint.add_argument(
        "--strict",
        action="store_true",
        help="Escalate WARN rules (SOC-L06/L07) to ERROR",
    )
    p_lint.add_argument("--cut-name", default=None, help="Ad-hoc CLI cut profile name")
    p_lint.add_argument(
        "--cut",
        action="append",
        default=[],
        help="Ad-hoc override <hier>=<rtl|ilm|etm>",
    )
    p_lint.set_defaults(func=_cmd_lint)

    p_imp = sub.add_parser(
        "import-raw-sdc", help="Offline prefix injector for legacy RAW_IP SDC"
    )
    p_imp.add_argument("src", help="Vendor raw .sdc file")
    p_imp.add_argument(
        "--hier",
        required=True,
        help="Target instance hierarchy path (e.g. u_peri_sub/u_eth_mac)",
    )
    p_imp.add_argument(
        "-o", "--output", required=True, help="Output converted .sdc file"
    )
    p_imp.set_defaults(func=_cmd_import_raw_sdc)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
