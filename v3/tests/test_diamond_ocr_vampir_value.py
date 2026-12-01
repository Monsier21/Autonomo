"""01.12 13:57: Vampir Hanniba, «Обычный алмаз 1 871» - подпись читалась, число нет (большой разрыв, тысячи с пробелом):
8 попыток подряд давали только подпись. Запасной путь: число справа читается отдельно, цифры склеиваются."""
from core import diamond_ocr as DO


def test_label_only_text_is_detected_and_has_no_digits():
    # именно то, что агент прочитал в 13:57: только подпись
    for t in ("обычный алмаз", "Обычный алмаз", "ОбЫЧНЫЙ алмаз"):
        assert DO.parse_digits_row(t) == ""
        assert DO.row_has_label(t)


def test_farm_and_chat_rows_are_not_the_label():
    assert not DO.row_has_label("Алмаз фарма 1 474/5 000")
    assert not DO.row_has_label("Perplexity успешно улучшает предмет")


def test_value_with_thousands_space_is_joined():
    assert DO.parse_value_only("1 871") == "1871"
    assert DO.parse_value_only("1\n871") == "1871"          # OCR разделил на две строки
    assert DO.parse_value_only("630") == "630"


def test_value_garbage_and_empty_are_rejected():
    assert DO.parse_value_only("") == ""
    assert DO.parse_value_only("абв") == ""
    assert DO.parse_value_only("12345678") == ""            # длиннее 7 цифр - не число алмазов
    assert DO.parse_value_only("0123") == ""                # ведущий ноль - мусор
