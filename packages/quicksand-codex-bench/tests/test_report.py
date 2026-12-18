"""Guard benchmark provenance and measurement ordering."""

from pathlib import Path

import pytest
from quicksand_codex_bench._report import load, summary
from quicksand_codex_bench._types import Sample

HEADER = ",".join(Sample.model_fields) + "\n"
ROW = "1,offline,m,2284afc4-a86d-44da-96a2-8c01188a8c31,200,240,410,,2,1\n"


def test_summary(tmp_path: Path) -> None:
    """Verify an even-sample median with no network or guest."""
    path = tmp_path / "runs.csv"
    path.write_text(
        HEADER
        + ROW
        + "2,offline,m,79e63ed2-e57d-4623-802a-c6fa720c35d4,202,260,440,,2,1\n"
    )
    report = summary(load(path))
    assert "250.00 ms" in report and "425.00 ms" in report
    assert "body written" not in report


@pytest.mark.parametrize(
    "rows",
    [
        "",
        ROW + ROW.replace("1,offline", "2,offline"),
        ROW.replace("200", "300"),
        ROW.replace("offline", "live"),
        ROW.replace("240", "nan"),
        ROW.replace(",,2", ",300,2"),
        ROW.replace(",,2", ",,1"),
    ],
)
def test_invalid_series(tmp_path: Path, rows: str) -> None:
    """Refuse missing, duplicate, non-finite, misordered or mislabeled data."""
    path = tmp_path / "bad.csv"
    path.write_text(HEADER + rows)
    with pytest.raises(ValueError):
        load(path)
