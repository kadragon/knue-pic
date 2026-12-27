"""Exercise the CI job against a synthetic site tree."""

import subprocess
from pathlib import Path

import pytest


SCAN = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "scan-site.sh"


@pytest.fixture
def site(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "vite.config.ts").touch()
    (tmp_path / "index.html").touch()
    (tmp_path / "src/app.ts").write_text("// 지도\nimport.meta.env.VITE_NAVER_MAP_CLIENT_ID", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("target", ["src/app.ts", "index.html", "vite.config.ts", "data/example.json"])
def test_site_scan_distinguishes_public_and_disallowed_identifiers(site, target):
    command = ["bash", "-e", str(SCAN)]
    assert subprocess.run(command, cwd=site).returncode == 0

    (site / target).write_text("NAVER_SEARCH_CLIENT_ID")
    result = subprocess.run(command, cwd=site, capture_output=True, text=True)
    assert result.returncode == 1
    assert "credential-shaped string found" in result.stdout
    assert "NAVER_SEARCH_CLIENT_ID" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("target", "content"),
    [
        ("data/nested/example.json", "sample".encode("utf-16")),
        ("src/app.ts", "sample".encode("utf-16-be")),
        ("src/favicon.ico", b"sample\x00icon"),
        ("vite.config.ts", b"sample\x00text"),
        ("index.html", b"sample\xff"),
    ],
)
def test_site_scan_rejects_unsupported_text(site, target, content):
    path = site / target
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    result = subprocess.run(["bash", "-e", str(SCAN)], cwd=site, capture_output=True)
    assert result.returncode == 1
    assert b"::error::" in result.stdout
    assert b"sample" not in result.stdout + result.stderr
    assert content not in result.stdout + result.stderr
