import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    ("case", "existing"), [("case1", "case1_pwr_led"), ("case2", "case2_l1_error"), ("case3", "02_pcb.json")]
)
def test_rebuild_refuses_existing_outputs(tmp_path: Path, case: str, existing: str) -> None:
    out = tmp_path / "out"
    out.mkdir()
    project_file = out / existing
    if project_file.suffix != ".json":
        project_file.mkdir()
        project_file = project_file / f"{existing}.eprj3"
    project_file.write_bytes(b"existing reviewer material")
    script = Path(__file__).resolve().parents[1] / "cases" / "rebuild.py"
    result = subprocess.run(
        [sys.executable, str(script), case, str(out)],
        env={**os.environ, "PYTHONUTF8": "1", "LCEDA_BIN": str(tmp_path / "unused")},
        capture_output=True,
        encoding="utf-8",
        timeout=15,
    )

    assert result.returncode == 1
    assert "输出路径已存在" in result.stderr
    assert project_file.read_bytes() == b"existing reviewer material"
    assert not (out / "logs").exists()
