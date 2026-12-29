from __future__ import annotations

import itertools
import tomllib
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from packaging.utils import canonicalize_name

from pre_commit_hooks.common.pyproject import (
    get_deptry_unused_packages,
    get_group_requirements,
    get_requirements,
    get_script_requirements,
)
from pre_commit_hooks.common.stubs import load_third_party_stubs
from pre_commit_hooks.processors import FileProcessor
from pre_commit_hooks.yaml import yaml


if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Iterable

    from packaging.requirements import Requirement
    from packaging.utils import NormalizedName
    from ruamel.yaml import CommentedMap  # type: ignore[attr-defined]

    import pre_commit_hooks
    from pre_commit_hooks.logger import Logger

    class Args(pre_commit_hooks.processors.Args):
        pyproject: Path
        lockfile: Path
        include_group: list[str]
        scripts: list[Path]


def _get_ignored_mypy_modules(tool: Mapping[str, object]) -> set[str]:
    mypy_cfg = tool.get("mypy")
    overrides = mypy_cfg.get("overrides") if isinstance(mypy_cfg, Mapping) else None
    if not isinstance(overrides, list):
        return set()

    ignored_modules: set[str] = set()
    for override in overrides:
        if (
            not isinstance(override, Mapping)
            or override.get("ignore_missing_imports") is not True
        ):
            continue
        raw_modules = override.get("module")
        module_list = (
            [raw_modules]
            if isinstance(raw_modules, str)
            else raw_modules
            if isinstance(raw_modules, list)
            else []
        )
        for raw_mod in module_list:
            if isinstance(raw_mod, str):
                top_mod = raw_mod.removesuffix(".*")
                if top_mod and "." not in top_mod:
                    ignored_modules.add(top_mod)
    return ignored_modules


def _get_deptry_mapped_packages(
    tool: Mapping[str, object],
    ignored_modules: set[str],
) -> set[NormalizedName]:
    deptry_cfg = tool.get("deptry")
    pkg_map = (
        deptry_cfg.get("package_module_name_map")
        if isinstance(deptry_cfg, Mapping)
        else None
    )
    if not isinstance(pkg_map, Mapping):
        return set()

    mapped: set[NormalizedName] = set()
    for pkg, mods in pkg_map.items():
        if not isinstance(pkg, str):
            continue
        mod_list = (
            [mods] if isinstance(mods, str) else mods if isinstance(mods, list) else []
        )
        if mod_list and all(
            isinstance(m, str) and m in ignored_modules for m in mod_list
        ):
            mapped.add(canonicalize_name(pkg))
    return mapped


def get_ignored_packages(
    pyproject_data: Mapping[str, object],
) -> set[NormalizedName]:
    ignored = get_deptry_unused_packages(pyproject_data)
    tool = pyproject_data.get("tool")
    if not isinstance(tool, Mapping):
        return ignored

    ignored_modules = _get_ignored_mypy_modules(tool)
    if not ignored_modules:
        return ignored

    return (
        ignored
        | {canonicalize_name(m) for m in ignored_modules}
        | _get_deptry_mapped_packages(tool, ignored_modules)
    )


def merge_requirements(
    reqs: Iterable[Requirement],
) -> dict[NormalizedName, set[NormalizedName]]:
    merged: defaultdict[NormalizedName, set[NormalizedName]] = defaultdict(set)
    for req in reqs:
        norm_pak = canonicalize_name(req.name)
        merged[norm_pak].update(canonicalize_name(e) for e in req.extras)
    return merged


def resolve_requirements(
    merged_reqs: dict[NormalizedName, set[NormalizedName]],
    merged_tc: dict[NormalizedName, set[NormalizedName]],
    third_party_stubs: Mapping[NormalizedName, NormalizedName] | None = None,
) -> dict[NormalizedName, set[NormalizedName]]:
    if third_party_stubs is None:
        third_party_stubs = load_third_party_stubs()
    resolved: defaultdict[NormalizedName, set[NormalizedName]] = defaultdict(set)
    for norm_pak, extras in merged_reqs.items():
        # Normally types-X, sometimes types-X-ts (e.g. types-pika-ts), X-stubs,
        # or a known mapping in third_party_stubs.toml (e.g. celery -> celery-types)
        candidates = [
            canonicalize_name(f"types-{norm_pak}"),
            canonicalize_name(f"types-{norm_pak}-ts"),
            canonicalize_name(f"{norm_pak}-stubs"),
            norm_pak,
        ]
        if (mapped := third_party_stubs.get(norm_pak)) is not None:
            candidates.insert(0, mapped)
        for tc_name in candidates:
            if tc_name in merged_tc:
                tc_extras = merged_tc[tc_name]
                combined_extras = (
                    extras | tc_extras if tc_name == norm_pak else tc_extras
                )
                resolved[tc_name].update(combined_extras)
                break
        else:
            resolved[norm_pak].update(extras)

    return resolved


def format_dep(
    norm_pak: NormalizedName,
    extras: set[NormalizedName],
    lockfile_packages: Mapping[NormalizedName, Mapping[str, str]],
) -> str:
    name = f"{norm_pak}[{",".join(sorted(extras))}]" if extras else str(norm_pak)
    lockfile_pkg = lockfile_packages.get(norm_pak)
    if lockfile_pkg is None:
        return name
    return f"{name}=={lockfile_pkg["version"]}"


class Processor(FileProcessor):
    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--configs",
            dest="files",
            nargs="*",
            default=[Path(".pre-commit-config.yaml")],
            type=Path,
        )
        parser.add_argument(
            "--pyproject",
            type=Path,
            default=Path("pyproject.toml"),
        )
        parser.add_argument(
            "--lockfile",
            type=Path,
            default=Path("uv.lock"),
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

        with args.pyproject.open("rb") as f:
            pyproject_data = tomllib.load(f)

        ignored = get_ignored_packages(pyproject_data)
        all_reqs = itertools.chain(
            get_requirements(pyproject_data, include_groups=args.include_group),
            get_script_requirements(args.scripts),
        )
        merged_reqs = {
            pak: extras
            for pak, extras in merge_requirements(all_reqs).items()
            if pak not in ignored
        }
        merged_tc = merge_requirements(
            get_group_requirements(pyproject_data, "typecheck")
        )
        resolved = resolve_requirements(merged_reqs, merged_tc)

        if args.lockfile.exists() or not args.scripts:
            with args.lockfile.open("rb") as f:
                lockfile_data = tomllib.load(f)
            lockfile_packages = {
                canonicalize_name(package["name"]): package
                for package in lockfile_data.get("package", [])
            }
        else:
            lockfile_packages = {}

        self.additional_deps = [
            format_dep(norm_pak, extras, lockfile_packages)
            for norm_pak, extras in resolved.items()
        ]

    def process_file_path_internal(self, file: Path, *, logger: Logger) -> None:  # ruff:ignore[unused-method-argument]
        with file.open("rb") as f:
            data = yaml.load(f)

        repos = data["repos"]
        mypy: CommentedMap | None = next(
            (hook for repo in repos for hook in repo["hooks"] if hook["id"] == "mypy"),
            None,
        )
        if mypy is None:
            msg = f"No mypy hook found in {file}"
            raise ValueError(msg)

        additional_dependencies = self.additional_deps or None
        # If the correct data is already present
        if mypy.get("additional_dependencies") == additional_dependencies:
            # Don't write it for performance, and to keep formatting
            return

        if additional_dependencies:
            mypy["additional_dependencies"] = additional_dependencies
        else:
            mypy.pop("additional_dependencies")

        with file.open("wb") as f:
            yaml.dump(data, f)


main = Processor.main
