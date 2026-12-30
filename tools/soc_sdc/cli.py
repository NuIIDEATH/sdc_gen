"""CLI entry point for soc_sdc v2.0 (init-template / build / lint / import-raw-sdc / yaml2xlsx / xlsx2yaml / diff)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .compiler import build_project
from .diff_tool import (
    diff_targets,
    format_diff_json,
    format_diff_markdown,
    format_diff_text,
)
from .excel_io import write_template_excel
from .raw_importer import import_raw_sdc
from .text_rules import write_scaffold_files
from .yaml_io import (
    YAML_SPEC_SUFFIXES,
    excel_to_yaml,
    load_spec,
    write_template_yaml,
    yaml_to_excel,
)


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
    fmt = args.format
    if fmt is None:
        fmt = "yaml" if out_path.suffix.lower() in YAML_SPEC_SUFFIXES else "xlsx"
    if fmt == "yaml":
        write_template_yaml(out_path, scope=scope)
    else:
        write_template_excel(out_path, scope=scope)
    scaffolds = write_scaffold_files(out_path, scope=scope)
    print(f"Created template ({fmt}): {out_path}")
    for s in scaffolds:
        print(f"Created scaffold: {s}")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    spec = load_spec(Path(args.spec))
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

    spec = load_spec(Path(args.spec))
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


def _cmd_yaml2xlsx(args: argparse.Namespace) -> int:
    out_path = yaml_to_excel(Path(args.src), Path(args.output), inline=args.inline)
    print(f"Converted YAML -> Excel: {out_path}")
    return 0


def _cmd_xlsx2yaml(args: argparse.Namespace) -> int:
    out_path = excel_to_yaml(Path(args.src), Path(args.output), inline=args.inline)
    print(f"Converted Excel -> YAML: {out_path}")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    report = diff_targets(
        Path(args.old),
        Path(args.new),
        expand_includes=not args.no_expand,
        dialect=args.dialect,
        include_comments=args.include_comments,
    )
    if args.format == "md":
        rendered = format_diff_markdown(report)
    elif args.format == "json":
        rendered = format_diff_json(report)
    else:
        rendered = format_diff_text(report)

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(rendered + "\n", encoding="utf-8")
        print(f"Wrote diff report ({args.format}): {out_p}")
    else:
        print(rendered)

    if args.exit_code and report.has_changes:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="soc_sdc",
        description=f"soc_sdc v{__version__} — Compile-time Static Multi-Dialect SoC SDC Compiler",
    )
    parser.add_argument("--version", action="version", version=f"soc_sdc {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init-template",
        help="Create 8-sheet Excel or YAML template & text rule scaffolds",
    )
    p_init.add_argument(
        "--scope",
        choices=["chip_top", "subsys", "CHIP_TOP", "SUBSYS"],
        default="chip_top",
    )
    p_init.add_argument(
        "--format",
        choices=["xlsx", "yaml"],
        default=None,
        help="Template format (auto-inferred from -o extension when omitted)",
    )
    p_init.add_argument(
        "-o", "--output", required=True, help="Output .xlsx or .yaml path"
    )
    p_init.set_defaults(func=_cmd_init_template)

    p_build = sub.add_parser(
        "build", help="Compile 3-dialect static SDC package from .xlsx or .yaml spec"
    )
    p_build.add_argument("spec", help="Input spec.xlsx or spec.yaml")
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

    p_lint = sub.add_parser(
        "lint", help="Run SOC-L01..SOC-L15 static signoff checks on .xlsx or .yaml spec"
    )
    p_lint.add_argument("spec", help="Input spec.xlsx or spec.yaml")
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

    p_y2x = sub.add_parser(
        "yaml2xlsx", help="Convert LLM-friendly spec.yaml into styled 8-sheet spec.xlsx"
    )
    p_y2x.add_argument("src", help="Input spec.yaml")
    p_y2x.add_argument("-o", "--output", required=True, help="Output spec.xlsx")
    p_y2x.add_argument(
        "--inline",
        action="store_true",
        help="Expand external INCLUDE cdc_rules.yaml and FILE exceptions/*.sdc inline",
    )
    p_y2x.set_defaults(func=_cmd_yaml2xlsx)

    p_x2y = sub.add_parser(
        "xlsx2yaml", help="Convert 8-sheet spec.xlsx into canonical LLM/Git spec.yaml"
    )
    p_x2y.add_argument("src", help="Input spec.xlsx")
    p_x2y.add_argument("-o", "--output", required=True, help="Output spec.yaml")
    p_x2y.add_argument(
        "--inline",
        action="store_true",
        help="Expand external INCLUDE cdc_rules.yaml and FILE exceptions/*.sdc inline",
    )
    p_x2y.set_defaults(func=_cmd_xlsx2yaml)

    p_diff = sub.add_parser(
        "diff",
        help="Semantic review diff between two specs (.xlsx/.yaml) or two compiled build dirs",
    )
    p_diff.add_argument("old", help="Baseline spec (.xlsx/.yaml) or build output dir")
    p_diff.add_argument("new", help="Updated spec (.xlsx/.yaml) or build output dir")
    p_diff.add_argument(
        "--format",
        choices=["text", "md", "json"],
        default="text",
        help="Diff output format (default: text)",
    )
    p_diff.add_argument(
        "-o", "--output", default=None, help="Optional file path to write diff report"
    )
    p_diff.add_argument(
        "--no-expand",
        action="store_true",
        help="Compare INCLUDE/FILE references as-is without expanding external rule files",
    )
    p_diff.add_argument(
        "--dialect",
        choices=["synopsys", "cadence", "vivado", "all"],
        default="synopsys",
        help="Dialect(s) to compare when diffing two build output directories",
    )
    p_diff.add_argument(
        "--include-comments",
        action="store_true",
        help="Include comment lines when diffing compiled SDC files",
    )
    p_diff.add_argument(
        "--exit-code",
        action="store_true",
        help="Return exit code 1 when semantic differences are detected",
    )
    p_diff.set_defaults(func=_cmd_diff)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
