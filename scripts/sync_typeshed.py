from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TypedDict

import requests


TYPESHED_STATS_URL = "https://raw.githubusercontent.com/AlexWaygood/typeshed-stats/main/examples/example.json"
DEFAULT_OUTPUT = Path("src/pre_commit_hooks/typeshed.json")
REQUIRED_FIELDS = (
    "package_name",
    "stub_distribution_name",
    "version",
    "package_status",
)


class TypeshedPackage(TypedDict):
    package_name: str
    stub_distribution_name: str
    version: str
    package_status: str


def strip_typeshed_data(raw: object) -> list[TypeshedPackage]:
    if not isinstance(raw, list) or not raw:
        msg = "Expected a non-empty JSON list from typeshed-stats"
        raise TypeError(msg)

    stripped: list[TypeshedPackage] = []
    for item in raw:
        if not isinstance(item, dict):
            msg = "Expected each entry in typeshed-stats to be a JSON object"
            raise TypeError(msg)
        for field in REQUIRED_FIELDS:
            if not isinstance(item.get(field), str):
                msg = f"Expected string field {field!r} in entry: {item!r}"
                raise TypeError(msg)
        if item["package_status"] == "STDLIB":
            continue
        stripped.append({
            "package_name": item["package_name"],
            "stub_distribution_name": item["stub_distribution_name"],
            "version": item["version"],
            "package_status": item["package_status"],
        })

    if not stripped:
        msg = "No non-stdlib packages found in typeshed-stats"
        raise ValueError(msg)

    stripped.sort(key=lambda pkg: pkg["package_name"].lower())
    return stripped


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Sync and strip typeshed-stats metadata for typecheck-group."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Read from a local JSON file instead of fetching from GitHub.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output JSON path (default: {DEFAULT_OUTPUT}).",
    )
    args = parser.parse_args(argv)

    if args.input is not None:
        raw: object = json.loads(args.input.read_text(encoding="utf-8"))
    else:
        response = requests.get(TYPESHED_STATS_URL, timeout=30)
        response.raise_for_status()
        raw = response.json()

    stripped = strip_typeshed_data(raw)
    args.output.write_text(
        json.dumps(stripped, indent=4) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
