from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "changelog-add.py"

CHANGELOG = """# Changelog

## [Unreleased]

### Changed

- first change

### Security

- a fix

### Changed

- second change

## [1.0.0] - 2026-01-01

### Changed

- released change
"""


def _add(path: Path, section: str, entry: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), section, entry, "--file", str(path)],
        capture_output=True,
        text=True,
    )


def test_adds_only_under_unreleased_and_merges_repeated_headings(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG, encoding="utf-8")

    assert _add(path, "Changed", "third change").returncode == 0
    assert _add(path, "Added", "- new thing").returncode == 0

    unreleased, released = path.read_text(encoding="utf-8").split("## [1.0.0]")
    assert unreleased.endswith(
        "## [Unreleased]\n\n### Added\n\n- new thing\n\n### Changed\n\n"
        "- first change\n- second change\n- third change\n\n### Security\n\n- a fix\n\n"
    )
    assert released == " - 2026-01-01\n\n### Changed\n\n- released change\n"


def test_refuses_without_unreleased_block(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG.md"
    path.write_text("# Changelog\n\n## [1.0.0]\n", encoding="utf-8")

    result = _add(path, "Fixed", "x")

    assert result.returncode != 0
    assert "no '## [Unreleased]'" in result.stderr
    assert path.read_text(encoding="utf-8") == "# Changelog\n\n## [1.0.0]\n"
