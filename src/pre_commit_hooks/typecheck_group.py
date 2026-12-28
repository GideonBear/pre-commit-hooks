from __future__ import annotations

import importlib.resources
import itertools
import json
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, override

import tomlkit
from packaging.requirements import Requirement
from packaging.specifiers import Specifier
from packaging.utils import canonicalize_name
from packaging.version import Version
from tomlkit.items import Array, Table
from tomlkit.toml_file import TOMLFile

from pre_commit_hooks.common.pyproject import (
    get_deptry_unused_packages,
    get_group_requirements,
    get_requirements,
    get_script_requirements,
)
from pre_commit_hooks.common.stubs import load_third_party_stubs
from pre_commit_hooks.processors import FileProcessor


if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Iterable, Mapping

    from packaging.utils import NormalizedName

    import pre_commit_hooks
    from pre_commit_hooks.logger import Logger

    class Args(pre_commit_hooks.processors.Args):
        lockfile: Path
        typeshed_data: Path | None
        include_group: list[str]
        scripts: list[Path]


class TypeshedPackage(TypedDict):
    package_name: str
    stub_distribution_name: str
    version: str
    package_status: str


type StubEntry = tuple[str, str | None]


def load_typeshed_data(path: Path | None) -> dict[NormalizedName, TypeshedPackage]:
    if path is None:
        raw_text = (
            importlib.resources
            .files("pre_commit_hooks")
            .joinpath("typeshed.json")
            .read_text(encoding="utf-8")
        )
    else:
        raw_text = path.read_text(encoding="utf-8")

    raw_data: list[TypeshedPackage] = json.loads(raw_text)
    return {
        canonicalize_name(pkg["package_name"]): pkg
        for pkg in raw_data
        if pkg["package_status"] != "STDLIB"
    }


def load_lockfile_versions(lockfile: Path) -> dict[NormalizedName, Version]:
    with lockfile.open("rb") as f:
        lockfile_data = tomllib.load(f)
    return {
        canonicalize_name(pkg["name"]): Version(pkg["version"])
        for pkg in lockfile_data.get("package", [])
        if "version" in pkg
    }


def merge_upper_bounds(
    requirements: Iterable[Requirement],
) -> dict[NormalizedName, list[str]]:
    merged: defaultdict[NormalizedName, list[str]] = defaultdict(list)
    for req in requirements:
        norm_name = canonicalize_name(req.name)
        bounds = merged[norm_name]
        for spec in req.specifier:
            if spec.operator in {"<", "<="}:
                spec_str = str(spec)
                if spec_str not in bounds:
                    bounds.append(spec_str)
    return merged


def resolve_stub_entry(
    stub: TypeshedPackage,
    locked_version: Version,
    upper_bounds: list[str],
    existing_tc: Mapping[NormalizedName, tuple[Requirement, str]],
) -> StubEntry | None:
    stub_name = canonicalize_name(stub["stub_distribution_name"])
    stub_spec = Specifier(stub["version"])
    base_version_str = stub_spec.version.removesuffix(".*")
    base_version = Version(base_version_str)
    comment: str | None = None

    if locked_version in stub_spec:
        if stub_spec.operator == "==" and not stub_spec.version.endswith(".*"):
            base_spec = f"=={stub_spec.version}.*"
        else:
            base_spec = str(stub_spec)
    elif locked_version > base_version:
        if stub["package_status"] == "OBSOLETE":
            return None
        base_spec = f">={base_version_str}"
        comment = f"Waiting for stubs to support {locked_version}"
    else:
        existing = existing_tc.get(stub_name)
        if existing is not None:
            existing_req, existing_raw = existing
            if locked_version in existing_req.specifier:
                return existing_raw, None
        base_spec = f"=={locked_version.major}.*"

    spec_str = ",".join([base_spec, *upper_bounds])
    return f"{stub_name}{spec_str}", comment


def read_existing_entries(array: Array) -> list[StubEntry]:
    entries: list[StubEntry] = []
    for line in array.as_string().splitlines():
        stripped = line.strip()
        if not stripped or stripped in {"[", "]"} or stripped.startswith("#"):
            continue
        parsed = tomlkit.parse(f"v = [{stripped}\n]")
        values = parsed["v"]
        if not isinstance(values, Array) or len(values) != 1:
            return []
        value = values[0]
        if not isinstance(value, str):
            return []
        comment: str | None = None
        if "#" in stripped:
            _, raw_comment = stripped.split("#", maxsplit=1)
            comment = raw_comment.strip()
        entries.append((value, comment))
    return entries


def entries_match(existing: list[StubEntry], expected: list[StubEntry]) -> bool:
    # Compare order-insensitively using parsed Requirements so pyproject-fmt
    # reformatting (sorting, trailing-zero stripping, comment alignment) does
    # not cause a hook fight.
    return len(existing) == len(expected) and {
        (Requirement(spec), comment) for spec, comment in existing
    } == {(Requirement(spec), comment) for spec, comment in expected}


def build_typecheck_array(entries: list[StubEntry]) -> Array:
    lines = ["["]
    for spec, comment in entries:
        line = f"    {json.dumps(spec)},"
        if comment is not None:
            line += f" # {comment}"
        lines.append(line)
    lines.append("]")
    value = tomlkit.value("\n".join(lines))
    assert isinstance(value, Array)  # ruff:ignore[assert]
    return value


def _read_existing_typecheck(
    data: Mapping[str, object],
) -> tuple[
    dict[NormalizedName, tuple[Requirement, str]], dict[NormalizedName, StubEntry]
]:
    existing_tc: dict[NormalizedName, tuple[Requirement, str]] = {}
    existing_entries: dict[NormalizedName, StubEntry] = {}
    raw_entries: list[StubEntry] = []

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, Table):
        tc_raw = dep_groups.get("typecheck")
        if isinstance(tc_raw, Array):
            raw_entries = read_existing_entries(tc_raw)
    if not raw_entries:
        raw_entries = [
            (str(req), None) for req in get_group_requirements(data, "typecheck")
        ]

    for raw_spec, comment in raw_entries:
        req = Requirement(raw_spec)
        norm_tc = canonicalize_name(req.name)
        existing_tc[norm_tc] = (req, raw_spec)
        existing_entries[norm_tc] = (raw_spec, comment)

    return existing_tc, existing_entries


class Processor(FileProcessor):
    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--pyproject",
            dest="files",
            nargs="*",
            default=[Path("pyproject.toml")],
            type=Path,
        )
        parser.add_argument(
            "--lockfile",
            type=Path,
            default=Path("uv.lock"),
        )
        parser.add_argument(
            "--typeshed-data",
            type=Path,
            default=None,
        )
        parser.add_argument(
            "--include-group",
            action="append",
            default=[],
        )
        parser.add_argument(
            "--scripts",
            nargs="+",
            type=Path,
            default=[],
        )

    def __init__(self, args: Args) -> None:
        super().__init__(args)
        self.scripts = args.scripts
        self.lockfile_versions = (
            load_lockfile_versions(args.lockfile)
            if args.lockfile.exists() or not args.scripts
            else {}
        )
        self.typeshed = load_typeshed_data(args.typeshed_data)
        self.third_party_stubs = load_third_party_stubs()
        self.include_groups = args.include_group

    def _resolve_package_entry(
        self,
        norm_name: NormalizedName,
        upper_bounds: list[str],
        existing_tc: Mapping[NormalizedName, tuple[Requirement, str]],
        existing_entries: Mapping[NormalizedName, StubEntry],
    ) -> StubEntry | None:
        stub = self.typeshed.get(norm_name)
        if stub is not None:
            locked_version = self.lockfile_versions.get(norm_name)
            if locked_version is not None:
                return resolve_stub_entry(
                    stub, locked_version, upper_bounds, existing_tc
                )
            if self.scripts and stub["package_status"] != "OBSOLETE":
                stub_name = canonicalize_name(stub["stub_distribution_name"])
                return existing_entries.get(stub_name, (str(stub_name), None))
            return None

        third_party_stub = self.third_party_stubs.get(norm_name)
        if third_party_stub is not None:
            return existing_entries.get(third_party_stub, (str(third_party_stub), None))
        return None

    def compute_entries(self, data: Mapping[str, object]) -> list[StubEntry]:
        existing_tc, existing_entries = _read_existing_typecheck(data)
        ignored = get_deptry_unused_packages(data)
        all_reqs = itertools.chain(
            get_requirements(data, include_groups=self.include_groups),
            get_script_requirements(self.scripts),
        )
        merged_reqs = {
            pak: bounds
            for pak, bounds in merge_upper_bounds(all_reqs).items()
            if pak not in ignored
        }

        entries: list[StubEntry] = []
        for norm_name, upper_bounds in merged_reqs.items():
            entry = self._resolve_package_entry(
                norm_name, upper_bounds, existing_tc, existing_entries
            )
            if entry is not None:
                entries.append(entry)
        return entries

    @override
    def process_file_path_internal(
        self,
        file: Path,
        *,
        logger: Logger,
    ) -> None:
        toml_file = TOMLFile(file)
        data = toml_file.read()
        entries = self.compute_entries(data)

        dep_groups = data.get("dependency-groups")
        existing_array = (
            dep_groups.get("typecheck") if isinstance(dep_groups, Table) else None
        )

        if not entries:
            if not isinstance(dep_groups, Table) or "typecheck" not in dep_groups:
                return
            del dep_groups["typecheck"]
            if not dep_groups:
                del data["dependency-groups"]
                file.write_text(
                    data.as_string().rstrip("\n") + "\n",
                    encoding="utf-8",
                )
            else:
                toml_file.write(data)
            return

        if isinstance(existing_array, Array) and entries_match(
            read_existing_entries(existing_array), entries
        ):
            return

        new_array = build_typecheck_array(entries)
        if isinstance(dep_groups, Table):
            dep_groups["typecheck"] = new_array
        else:
            data.add(tomlkit.nl())
            new_table = tomlkit.table()
            new_table["typecheck"] = new_array
            data["dependency-groups"] = new_table

        toml_file.write(data)


main = Processor.main
