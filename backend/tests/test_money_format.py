from app.utils.money import format_amount


def test_whole_sek_amount_uses_space_thousands_and_kr() -> None:
    assert format_amount(149900, "sek") == "1 499 kr"
    assert format_amount(99000, "SEK") == "990 kr"


def test_fractional_sek_amount_uses_decimal_comma() -> None:
    assert format_amount(12345, "sek") == "123,45 kr"
    assert format_amount(100050, "sek") == "1 000,50 kr"


def test_non_sek_currency_keeps_iso_code() -> None:
    assert format_amount(1200, "eur") == "12 EUR"


def test_negative_amount_keeps_sign() -> None:
    assert format_amount(-250, "sek") == "-2,50 kr"
