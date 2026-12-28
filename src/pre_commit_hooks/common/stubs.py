from __future__ import annotations

import importlib.resources
import tomllib
from typing import TYPE_CHECKING

from packaging.utils import canonicalize_name


if TYPE_CHECKING:
    from packaging.utils import NormalizedName


def load_third_party_stubs() -> dict[NormalizedName, NormalizedName]:
    raw_text = (
        importlib.resources
        .files("pre_commit_hooks")
        .joinpath("third_party_stubs.toml")
        .read_text(encoding="utf-8")
    )
    sections: dict[str, dict[str, str]] = tomllib.loads(raw_text)
    return {
        canonicalize_name(pkg): canonicalize_name(stub)
        for stubs in sections.values()
        for pkg, stub in stubs.items()
    }
