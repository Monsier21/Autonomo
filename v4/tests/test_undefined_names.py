"""Guard: no undefined names in the code (a typo like t1 instead of t only shows up at run time)."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_no_undefined_names():
    p = subprocess.run([sys.executable, "-m", "pyflakes", "autonomo", "core", "plugins", "agent.py"],
                       cwd=ROOT, capture_output=True, text=True)
    if "No module named pyflakes" in p.stderr:
        import pytest
        pytest.skip("pyflakes not installed")
    bad = [l for l in p.stdout.splitlines() if "undefined name" in l]
    assert not bad, "\n".join(bad)
