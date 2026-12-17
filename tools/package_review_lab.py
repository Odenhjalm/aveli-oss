"""Package the two reviewed static files from an exact Git revision for Pages."""

import argparse
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]
MARKER = b'const publishedCommit = "";'


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def package(revision: str, destination: Path) -> None:
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("A full commit SHA is required")
    if git("rev-parse", "HEAD").decode().strip() != revision:
        raise ValueError("The checked-out revision differs from the requested commit")

    files = {}
    for name in ("index.html", "observations.json"):
        path = f"examples/{name}"
        if not git("ls-tree", revision, "--", path).startswith(b"100644 blob "):
            raise ValueError(f"Expected a regular tracked file at {path}")
        files[name] = git("show", f"{revision}:{path}")

    if files["index.html"].count(MARKER) != 1:
        raise ValueError("Expected exactly one offline source marker")
    files["index.html"] = files["index.html"].replace(
        MARKER, f'const publishedCommit = "{revision}";'.encode()
    )
    # Keep header destinations valid even before JavaScript runs.
    base = f"https://github.com/Odenhjalm/aveli-oss/blob/{revision}/"
    for path in ("README.md", "docs/ARCHITECTURE.md"):
        files["index.html"] = files["index.html"].replace(
            f'href="../{path}"'.encode(), f'href="{base}{path}"'.encode()
        )
    with tarfile.open(destination, "x", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, BytesIO(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    package(args.revision, args.destination)
