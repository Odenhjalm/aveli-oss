
from __future__ import annotations

import os
import tempfile

import pytest


def symlinks_supported() -> bool:
    with tempfile.TemporaryDirectory() as directory:
        target = os.path.join(directory, "target")
        link = os.path.join(directory, "link")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("x")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            return False
        return os.path.islink(link)


requires_symlinks = pytest.mark.skipif(
    not symlinks_supported(),
    reason="symlink creation needs Developer Mode or an elevated shell on Windows",
)
