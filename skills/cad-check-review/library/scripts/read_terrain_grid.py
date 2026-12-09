"""Read a DWG (or its native inventory) and classify terrain/grid evidence for section drafting."""

import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "components" / "terrain_grid"))
from recognize_terrain import recognize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--profile",
        type=Path,
        help="Project-specific source roles, units, mapped destination layers and coverage",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native-dir", type=Path, help="New run directory for an original DWG")
    parser.add_argument(
        "--tianzheng", action="store_true", help="Load the Tianzheng elevation reader on a private desktop"
    )
    parser.add_argument("--python-packages", type=Path, default=ENGINE / ".tools" / "terrain-python")
    args = parser.parse_args()
    if args.output.resolve() in {p.resolve() for p in (args.source, args.profile) if p}:
        parser.error("识别输出必须与输入文件分开")
    if args.python_packages.is_dir():
        sys.path.insert(0, str(args.python_packages.resolve()))
    profile = json.loads(args.profile.read_text("utf-8-sig")) if args.profile else {}
    if args.source.suffix.lower() == ".dwg":
        parser.error("移机包可读取原生清单 JSON 或格网。DWG 原生提取请先在目标机绑定 CAD 宿主。")
    else:
        inventory = json.loads(args.source.read_text("utf-8-sig"))
    result = recognize(inventory, profile)
    source = inventory.get("source")
    if isinstance(source, dict) and isinstance(source.get("host"), dict):
        result["native_readback"] = source["host"]
    out = args.output.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + "." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), "utf-8")
    tmp.replace(out)
    print(
        json.dumps(
            {
                "output": str(out),
                "surface_counts": {k: len(v) for k, v in result["surfaces"].items()},
                "cells": len(result["grid"]["cells"]),
                "review": len(result["review"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
