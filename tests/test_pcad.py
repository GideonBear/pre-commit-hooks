from __future__ import annotations

import pytest
import responses
from packaging.utils import canonicalize_name

from pre_commit_hooks import pcad
from tests.base import TCFormatterBase


class TC(TCFormatterBase):
    hook_module = pcad

    def __init__(
        self,
        inp: str,
        *,
        pyproject: str = "pyproject.toml",
        lockfile: str = "uv.lock",
        include_groups: tuple[str, ...] = (),
        scripts: tuple[str, ...] = (),
    ) -> None:
        args = ["--configs", inp, "--pyproject", pyproject, "--lockfile", lockfile]
        for group in include_groups:
            args.extend(["--include-group", group])
        if scripts:
            args.extend(["--scripts", *scripts])
        super().__init__(inp, args)


test_cases = [
    *TC.out_double("add.yaml"),
    *TC.out_double("remove.yaml", pyproject="remove-pyproject.toml"),
    *TC.out_double("sort.yaml"),
    *TC.out_double("extra.yaml"),
    *TC.out_double("normalize.yaml", pyproject="normalize-pyproject.toml"),
    *TC.out_double(
        "groups-and-extras.yaml",
        pyproject="groups-and-extras-pyproject.toml",
        include_groups=("test",),
    ),
    *TC.out_double(
        "groups-excluded.yaml", pyproject="groups-and-extras-pyproject.toml"
    ),
    *TC.out_double("mypy-overrides.yaml", pyproject="mypy-overrides-pyproject.toml"),
    *TC.out_double(
        "scripts.yaml",
        pyproject="scripts-pyproject.toml",
        lockfile="missing.lock",
        scripts=("scripts",),
    ),
    TC(
        "scripts-out.yaml",
        pyproject="scripts-pyproject.toml",
        lockfile="empty.lock",
        scripts=("scripts",),
    ),
]


@pytest.mark.parametrize(
    "test_case",
    test_cases,
    ids=repr,
)
@responses.activate
def test_pcad(test_case: TC) -> None:
    test_case.run()


def test_resolve_requirements_exact_stub_matching() -> None:
    merged_reqs = {
        canonicalize_name("flask"): set(),
        canonicalize_name("flask-migrate"): set(),
        canonicalize_name("pika"): set(),
        canonicalize_name("django"): set(),
        canonicalize_name("celery"): set(),
    }
    merged_tc = {
        canonicalize_name("types-flask-migrate"): set(),
        canonicalize_name("types-pika-ts"): set(),
        canonicalize_name("django-stubs"): set(),
        canonicalize_name("celery-types"): set(),
    }
    assert pcad.resolve_requirements(merged_reqs, merged_tc) == {
        canonicalize_name("flask"): set(),
        canonicalize_name("types-flask-migrate"): set(),
        canonicalize_name("types-pika-ts"): set(),
        canonicalize_name("django-stubs"): set(),
        canonicalize_name("celery-types"): set(),
    }
