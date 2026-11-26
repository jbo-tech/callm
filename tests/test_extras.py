import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_extras.sh"


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_import_works_with_each_extra_alone():
    proc = subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True, timeout=300
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[api] import callm ok" in proc.stdout
    assert "[cli] import callm ok" in proc.stdout
