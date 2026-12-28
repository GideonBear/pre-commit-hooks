from __future__ import annotations

import importlib.resources
import json
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, override

from packaging.utils import canonicalize_name
from tomlkit.toml_file import TOMLFile

from pre_commit_hooks.common.pyproject import get_requirements
from pre_commit_hooks.processors import FileProcessor


if TYPE_CHECKING:
    from argparse import ArgumentParser

    from packaging.utils import NormalizedName

    import pre_commit_hooks
    from pre_commit_hooks.logger import Logger

    class Args(pre_commit_hooks.processors.Args):
        lockfile: Path
        typeshed_data: Path | None


class TypeshedPackage(TypedDict):
    package_name: str
    stub_distribution_name: str
    version: str
    package_status: str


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

    def __init__(self, args: Args) -> None:
        super().__init__(args)
        self.lockfile = args.lockfile
        self.typeshed = load_typeshed_data(args.typeshed_data)

    @override
    def process_file_path_internal(
        self,
        file: Path,
        *,
        logger: Logger,
    ) -> None:
        toml_file = TOMLFile(file)
        data = toml_file.read()

        # TODO(GideonBear): get the previous and don't throw it away!
        #  If it is compatible, keep it.
        # TODO(GideonBear): check for ==OBSOLETE and compute stub specifiers
        #  from self.typeshed & self.lockfile

        _requirements = list(get_requirements(data, exclude_groups=("typecheck",)))

        toml_file.write(data)


main = Processor.main
