from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from packaging.utils import NormalizedName


def parse_requirement(spec: str) -> Requirement:
    requirement = Requirement(spec)
    if requirement.url:
        msg = "Requirement urls not supported"
        raise Exception(msg)  # ruff:ignore[raise-vanilla-class]
    if requirement.marker:
        msg = "Requirement markers not supported"
        raise Exception(msg)  # ruff:ignore[raise-vanilla-class]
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
