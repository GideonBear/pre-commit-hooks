from __future__ import annotations

import itertools
import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version


if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Collection, Iterable, Iterator

    from packaging.utils import NormalizedName


_PEP723_RE = re.compile(
    r"(?m)^# /// (?P<type>[a-zA-Z0-9-]+)$\s(?P<content>(^#(| .*)$\s)+)^# ///$"
)


def parse_requirement(spec: str) -> Requirement:
    requirement = Requirement(spec)
    if requirement.url:
        msg = "Requirement urls not supported"
        raise Exception(msg)  # ruff:ignore[raise-exception-or-base-exception]
    return requirement


def _get_mapping(data: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = data.get(key)
    return value if isinstance(value, Mapping) else {}


def _get_str_specs(value: object) -> Iterator[str]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for entry in value:
            if isinstance(entry, str):
                yield entry


def _get_project_name(data: Mapping[str, object]) -> NormalizedName | None:
    name = _get_mapping(data, "project").get("name")
    return canonicalize_name(name) if isinstance(name, str) else None


def _iter_requirements(
    specs: Iterable[str],
    *,
    project_name: NormalizedName | None,
) -> Iterator[Requirement]:
    for req in map(parse_requirement, specs):
        if canonicalize_name(req.name) == project_name:
            continue
        yield req


def _iter_group_specs(
    dep_groups: Mapping[str, object],
    group_names: Iterable[str],
    *,
    seen: set[str] | None = None,
) -> Iterator[str]:
    if seen is None:
        seen = set()
    for group_name in group_names:
        if group_name in seen:
            continue
        seen.add(group_name)
        entries = dep_groups.get(group_name)
        if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
            continue
        for entry in entries:
            if isinstance(entry, str):
                yield entry
            elif isinstance(entry, Mapping):
                included = entry.get("include-group")
                if isinstance(included, str):
                    yield from _iter_group_specs(dep_groups, (included,), seen=seen)


def get_requirements(
    data: Mapping[str, object],
    *,
    include_groups: Iterable[str] = (),
) -> Iterator[Requirement]:
    project = _get_mapping(data, "project")
    project_name = _get_project_name(data)

    raw_specs = list(_get_str_specs(project.get("dependencies")))
    for extra_deps in _get_mapping(project, "optional-dependencies").values():
        raw_specs.extend(_get_str_specs(extra_deps))

    raw_specs.extend(
        _iter_group_specs(
            _get_mapping(data, "dependency-groups"),
            include_groups,
            seen={"typecheck"},
        )
    )

    yield from _iter_requirements(raw_specs, project_name=project_name)


def get_group_requirements(
    data: Mapping[str, object],
    group_name: str,
) -> Iterator[Requirement]:
    entries = _get_mapping(data, "dependency-groups").get(group_name)
    yield from _iter_requirements(
        _get_str_specs(entries), project_name=_get_project_name(data)
    )


def get_deptry_unused_packages(data: Mapping[str, object]) -> set[NormalizedName]:
    deptry = _get_mapping(_get_mapping(data, "tool"), "deptry")
    per_rule = _get_mapping(deptry, "per_rule_ignores")
    return {canonicalize_name(pkg) for pkg in _get_str_specs(per_rule.get("DEP002"))}


def _iter_script_files(paths: Iterable[Path]) -> Iterator[Path]:
    for path in paths:
        if path.is_dir():
            yield from sorted(p for p in path.rglob("*.py") if p.is_file())
        else:
            yield path


def _parse_pep723_script(text: str) -> Mapping[str, object]:
    blocks = [m for m in _PEP723_RE.finditer(text) if m.group("type") == "script"]
    if not blocks:
        return {}
    content = "".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in blocks[0].group("content").splitlines(keepends=True)
    )
    return tomllib.loads(content)


def get_script_requirements(paths: Iterable[Path]) -> Iterator[Requirement]:
    for script_file in _iter_script_files(paths):
        metadata = _parse_pep723_script(script_file.read_text(encoding="utf-8"))
        yield from map(parse_requirement, _get_str_specs(metadata.get("dependencies")))


def get_all_requirements(
    data: Mapping[str, object],
    *,
    include_groups: Iterable[str] = (),
    scripts: Iterable[Path] = (),
    ignored: Collection[NormalizedName] = (),
) -> Iterator[Requirement]:
    all_reqs = itertools.chain(
        get_requirements(data, include_groups=include_groups),
        get_script_requirements(scripts),
    )
    for req in all_reqs:
        if canonicalize_name(req.name) not in ignored:
            yield req


def load_lockfile_versions(
    lockfile: Path,
    *,
    optional: bool = False,
) -> dict[NormalizedName, Version]:
    if optional and not lockfile.exists():
        return {}
    with lockfile.open("rb") as f:
        lockfile_data = tomllib.load(f)
    return {
        canonicalize_name(pkg["name"]): Version(pkg["version"])
        for pkg in lockfile_data.get("package", [])
        if "version" in pkg
    }


def add_dependency_arguments(parser: ArgumentParser) -> None:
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
