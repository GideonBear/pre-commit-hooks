from __future__ import annotations

import pytest
import responses

from pre_commit_hooks import typecheck_group
from tests.base import TCFormatterBase


class TC(TCFormatterBase):
    hook_module = typecheck_group

    def __init__(self, inp: str) -> None:
        super().__init__(
            inp,
            [
                "--pyproject",
                inp,
                "--lockfile",
                "uv.lock",
                "--typeshed-data",
                "typeshed.json",
            ],
        )


test_cases = [
    *TC.out_double("complex.toml"),
    TC("reuse.toml"),
    *TC.out_double("reuse-incompatible.toml"),
    *TC.out_double("update.toml"),
    *TC.out_double("remove.toml"),
    *TC.out_double("remove-all.toml"),
    *TC.out_double("remove-only-group.toml"),
    *TC.out_double("groups.toml"),
    *TC.out_double("deptry-dep002.toml"),
    TC("pyproject-fmt.toml"),
]


@pytest.mark.parametrize(
    "test_case",
    test_cases,
    ids=repr,
)
@responses.activate
def test_typecheck_group(test_case: TC) -> None:
    test_case.run()
