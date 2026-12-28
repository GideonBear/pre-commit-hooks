from __future__ import annotations

import tomllib
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from pre_commit_hooks.processors import FileProcessor
from pre_commit_hooks.yaml import yaml


if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Iterable

    from packaging.utils import NormalizedName
    from ruamel.yaml import CommentedMap  # type: ignore[attr-defined]

    import pre_commit_hooks
    from pre_commit_hooks.logger import Logger

    class Args(pre_commit_hooks.processors.Args):
        pyproject: Path
        lockfile: Path


def parse_requirement(spec: str) -> Requirement:
    requirement = Requirement(spec)
    if requirement.url:
        msg = "Requirement urls not supported"
        raise Exception(msg)  # ruff:ignore[raise-vanilla-class]
    if requirement.marker:
        msg = "Requirement markers not supported"
        raise Exception(msg)  # ruff:ignore[raise-vanilla-class]
    return requirement


def merge_requirements(
    specs: Iterable[str],
    *,
    project_name: NormalizedName | None,
) -> dict[NormalizedName, set[NormalizedName]]:
    merged: defaultdict[NormalizedName, set[NormalizedName]] = defaultdict(set)
    for req in map(parse_requirement, specs):
        norm_pak = canonicalize_name(req.name)
        if norm_pak == project_name:
            continue
        merged[norm_pak].update(canonicalize_name(e) for e in req.extras)
    return merged


def resolve_requirements(
    merged_reqs: dict[NormalizedName, set[NormalizedName]],
    merged_tc: dict[NormalizedName, set[NormalizedName]],
) -> dict[NormalizedName, set[NormalizedName]]:
    resolved: defaultdict[NormalizedName, set[NormalizedName]] = defaultdict(set)
    for norm_pak, extras in merged_reqs.items():
        for tc_name, tc_extras in merged_tc.items():
            # Normally types-X, sometimes types-X-ts
            if norm_pak in tc_name:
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
    lockfile_packages: dict[NormalizedName, dict[str, str]],
) -> str:
    lockfile_version = lockfile_packages[norm_pak]["version"]
    if extras:
        extras_str = ",".join(sorted(extras))
        return f"{norm_pak}[{extras_str}]=={lockfile_version}"
    return f"{norm_pak}=={lockfile_version}"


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

    def __init__(self, args: Args) -> None:
        super().__init__(args)

        with args.pyproject.open("rb") as f:
            pyproject_data = tomllib.load(f)

        project = pyproject_data.get("project", {})
        project_name = canonicalize_name(project["name"]) if "name" in project else None

        raw_requirements: list[str] = list(project.get("dependencies", []))
        for extra_deps in project.get("optional-dependencies", {}).values():
            raw_requirements.extend(extra_deps)

        raw_typecheck: list[str] = []
        for group_name, entries in pyproject_data.get("dependency-groups", {}).items():
            # PEP 735 {"include-group": ...} dicts are skipped since all groups are read
            group_specs = [entry for entry in entries if isinstance(entry, str)]
            if group_name == "typecheck":
                raw_typecheck.extend(group_specs)
            else:
                raw_requirements.extend(group_specs)

        merged_reqs = merge_requirements(raw_requirements, project_name=project_name)
        merged_tc = merge_requirements(raw_typecheck, project_name=project_name)
        resolved = resolve_requirements(merged_reqs, merged_tc)

        with args.lockfile.open("rb") as f:
            lockfile_data = tomllib.load(f)
        lockfile_packages = {
            canonicalize_name(package["name"]): package
            for package in lockfile_data["package"]
        }

        self.additional_deps = [
            format_dep(norm_pak, extras, lockfile_packages)
            for norm_pak, extras in resolved.items()
        ]

    def process_file_path_internal(self, file: Path, *, logger: Logger) -> None:  # ruff:ignore[unused-method-argument]
        with file.open("rb") as f:
            data = yaml.load(f)

        repos = data["repos"]
        mypy: CommentedMap
        mypy = next(
            hook
            for repo_i, repo in enumerate(repos)
            for hook in repo["hooks"]
            if hook["id"] == "mypy"
        )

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
