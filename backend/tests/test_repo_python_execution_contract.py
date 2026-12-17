"""Check offline source verification and interpreter isolation."""

import ast
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]


def test_source_check_uses_only_standard_library_and_current_interpreter():
    script = (ROOT / "tools/check_source.py").read_text()
    for node in ast.walk(ast.parse(script)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module]
        else:
            continue
        assert all(name.split(".")[0] in sys.stdlib_module_names for name in modules)
    assert "sys.version_info >= (3, 11)" in script
    assert 'sys.executable, "-IB", "examples/review_lab.py", "--check"' in script


def test_guide_and_ci_use_the_same_isolated_check():
    for path in ("README.md", ".github/workflows/checks.yml"):
        assert "python3 -IB tools/check_source.py" in (ROOT / path).read_text()
