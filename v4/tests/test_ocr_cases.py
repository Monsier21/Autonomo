"""Снимки распознавания (training/ocr_cases): разбор строк находит все подписи, которые на снимке есть,
даже если распознавание порвало слово («почт а»). Новые случаи агент сохраняет сам - тест подхватит их."""
import os

import pytest

from core import ocrcases

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = ocrcases.load_cases(BASE)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_labels_on_snapshot_are_found(case):
    unmatched, absent = ocrcases.check_lines(case["lines"], case["expect"])
    assert not unmatched, f"на снимке есть, но разбор не находит: {unmatched}"
