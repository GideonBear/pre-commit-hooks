from __future__ import annotations

import pytest
import responses
from packaging.specifiers import Specifier
from packaging.version import Version

from pre_commit_hooks import typecheck_group
from tests.base import TCFormatterBase


class TC(TCFormatterBase):
    hook_module = typecheck_group

    def __init__(
        self,
        inp: str,
        *,
        lockfile: str = "uv.lock",
        include_groups: tuple[str, ...] = (),
        scripts: tuple[str, ...] = (),
    ) -> None:
        args = [
            "--pyproject",
            inp,
            "--lockfile",
            lockfile,
            "--typeshed-data",
            "typeshed.json",
        ]
        for group in include_groups:
            args.extend(["--include-group", group])
        if scripts:
            args.extend(["--scripts", *scripts])
        super().__init__(inp, args)


test_cases = [
    *TC.out_double("complex.toml"),
    TC("reuse.toml"),
    *TC.out_double("reuse-incompatible.toml"),
    *TC.out_double("update.toml"),
    *TC.out_double("remove.toml"),
    *TC.out_double("remove-all.toml"),
    *TC.out_double("remove-only-group.toml"),
    *TC.out_double("groups.toml", include_groups=("dev",)),
    *TC.out_double("groups-default.toml"),
    *TC.out_double("deptry-dep002.toml"),
    *TC.out_double("third-party-stubs.toml"),
    TC("pyproject-fmt.toml"),
    *TC.out_double("scripts.toml", lockfile="missing.lock", scripts=("scripts",)),
]


@pytest.mark.parametrize(
    "test_case",
    test_cases,
    ids=repr,
)
@responses.activate
def test_typecheck_group(test_case: TC) -> None:
    test_case.run()


def test_bundled_typeshed_data_is_valid() -> None:
    data = typecheck_group.load_typeshed_data(None)
    assert data
    for stub in data.values():
        assert stub["package_name"]
        assert stub["stub_distribution_name"]
        assert stub["package_status"]
        spec = Specifier(stub["version"])
        Version(spec.version.removesuffix(".*"))
