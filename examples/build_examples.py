"""Generate a self-contained v2.0 example workspace and compile it."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from soc_sdc.compiler import build_project
from soc_sdc.excel_io import parse_excel

from tests.fixtures_v2 import build_v2_fixture_workspace


def main() -> None:
    ex_dir = Path(__file__).resolve().parent / "v2_demo"
    spec_p = build_v2_fixture_workspace(ex_dir)
    spec = parse_excel(spec_p)
    out_dir = ex_dir / "out" / "demo_soc_sdc"
    res = build_project(spec, out_dir)
    print(f"Example spec:     {spec_p}")
    print(f"Example manifest: {res.manifest_path}")
    print(f"Example audit:    {res.audit_report_path}")


if __name__ == "__main__":
    main()
