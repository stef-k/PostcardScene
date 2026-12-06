import re
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
METADATA = ".github/workflows/package-metadata.yml"


def selects_paths(workflow, paths):
    # Read the block-style path filter that actionlint validates separately.
    trigger = re.search(
        r"^on:\n  pull_request:\n    (paths(?:-ignore)?):\n((?:      - '[^'\n]+'\n)+)(?=\n|\Z)",
        (WORKFLOWS / workflow).read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert trigger is not None, f"Missing PR path filter in {workflow}"
    patterns = re.findall(r"'([^']+)'", trigger[2])
    ignore = trigger[1] == "paths-ignore"
    return any(
        any(fnmatchcase(path, pattern) for pattern in patterns) != ignore
        for path in paths
    )


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        pytest.param((".gitignore",), (True, False), id="edit-toolchain-input"),
        pytest.param(("pytest.ini",), (True, False), id="add-toolchain-input"),
        pytest.param((".github/workflows/new.yml",), (True, False), id="add-workflow"),
        # The deleted workflow cannot run, even though its path matches its filter.
        pytest.param((METADATA,), (True, True), id="delete-metadata-workflow"),
        pytest.param(
            ("docs/operations/runtime.md", "AGENTS.md"), (False, False), id="docs-only"
        ),
        pytest.param(("README.md", "LICENSE"), (False, True), id="metadata-only"),
        pytest.param(
            ("docs/index.md", "README.md", ".gitignore"), (True, True), id="mixed-pr"
        ),
    ],
)
def test_pull_request_path_filters(paths, expected):
    quality = selects_paths("quality.yml", paths)
    metadata = selects_paths("package-metadata.yml", paths)
    assert (quality, metadata) == expected
