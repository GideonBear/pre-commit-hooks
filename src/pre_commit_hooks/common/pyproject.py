from __future__ import annotations

from typing import TYPE_CHECKING, Any

from packaging.requirements import Requirement


if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping


def get_requirements(data: Mapping[str, Any]) -> Iterator[Requirement]:
    for requirement in map(Requirement, data["project"]["dependencies"]):
        if requirement.url:
            msg = "Requirement urls not supported"
            raise Exception(msg)  # noqa: TRY002
        if requirement.marker:
            msg = "Requirement markers not supported"
            raise Exception(msg)  # noqa: TRY002

        yield requirement
