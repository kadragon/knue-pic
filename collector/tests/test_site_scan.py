"""Exercise the CI job against a synthetic site tree."""

import subprocess
from pathlib import Path

import pytest


SCAN = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "scan-site.sh"


@pytest.mark.parametrize("target", ["src/app.ts", "index.html", "vite.config.ts", "data/example.json"])
def test_site_scan_distinguishes_public_and_disallowed_identifiers(tmp_path, target):
    (tmp_path / "src").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "vite.config.ts").touch()
    (tmp_path / "index.html").touch()
    (tmp_path / "src/app.ts").write_text("import.meta.env.VITE_NAVER_MAP_CLIENT_ID")
    command = ["bash", "-e", str(SCAN)]
    assert subprocess.run(command, cwd=tmp_path).returncode == 0

    (tmp_path / target).write_text("NAVER_SEARCH_CLIENT_ID")
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "credential-shaped string found" in result.stdout
    assert "NAVER_SEARCH_CLIENT_ID" not in result.stdout + result.stderr
