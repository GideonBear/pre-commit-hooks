from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from packaging.requirements import Requirement
from tomlkit.toml_file import TOMLFile

from pre_commit_hooks.common.pyproject import get_requirements
from pre_commit_hooks.processors import FileProcessor


if TYPE_CHECKING:
    from argparse import ArgumentParser

    import pre_commit_hooks
    from pre_commit_hooks.logger import Logger

    class Args(pre_commit_hooks.processors.Args):
        pyproject: Path
        lockfile: Path


class Processor(FileProcessor):
    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--lockfile",
            type=Path,
            default=Path("uv.lock"),
        )

    def process_file_path_internal(  # noqa: PLR6301
        self,
        file: Path,
        *,
        logger: Logger,
    ) -> None:
        toml_file = TOMLFile(file)
        data = toml_file.read()

        # TODO: get the previous and don't throw it away!
        #  If it is compatible, keep it.

        requirements = list(get_requirements(data, exclude_groups=("typecheck",)))

        # TODO: this thingy
        if data.get("requires-python") is not None:
            # If the correct data is already present
            if data.get("requires-python") == new:
                # Don't write it for performance, and to keep formatting
                return
            data["requires-python"] = new

        toml_file.write(data)


main = Processor.main


with Path("example.json").open("r", encoding="utf-8") as f:
    data = json.load(f)
    self.typeshed = {p["package_name"]: p for p in data}

if requirement.name in self.typeshed:
    stub = self.typeshed[requirement.name]
    # TODO: check for ==OBSOLETE
    spec = Specifier(stub["version"])
    comment = None
    if lockfile_version not in spec:
        spec = Specifier(f">={spec.version}")
        comment = f"Waiting on typeshed to officially support {lockfile_version}"
    req = Requirement(f"{stub['stub_distribution_name']}{spec}")
    return str(req), comment
