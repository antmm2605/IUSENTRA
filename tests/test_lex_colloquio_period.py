from datetime import date

import pytest

from web.services.lex_colloquio_studio import Clarify, norm, period, topic


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("che udienze ho il 18 gennaio 2027", date(2027, 1, 18)),
        ("che udienze ho il 18 gennaio 2026", date(2026, 1, 18)),
        ("che udienze ho il 18 dicembre", date(2026, 12, 18)),
        ("che udienze ho il 12 dicembre", date(2026, 12, 12)),
        ("che udienze ho il 18 01 2027", date(2027, 1, 18)),
        ("che udienze ho domani", date(2026, 12, 13)),
    ],
)
def test_named_date_does_not_change_an_explicit_year(question, expected):
    assert period(question, date(2026, 12, 12), "udienze") == (expected, expected)


def test_yearless_past_date_asks_for_year_before_querying_agenda():
    with pytest.raises(Clarify, match="Di quale anno"):
        period("che udienze ho il 18 gennaio", date(2026, 12, 12), "udienze")


def test_invalid_date_asks_for_clarification():
    with pytest.raises(Clarify, match="non è valida"):
        period("che udienze ho il 31 febbraio", date(2026, 12, 12), "udienze")


def test_incoming_pec_is_not_delivery_evidence():
    assert topic("quali pec sono arrivate", None) == "pec"
    with pytest.raises(Clarify, match="Non posso confermare la consegna"):
        topic(norm("La PEC è stata consegnata?"), None)


def test_yearless_date_stays_valid_in_january():
    today = date(2027, 1, 3)
    expected = date(2027, 1, 18)
    assert period("che udienze ho il 18 gennaio", today, "udienze") == (expected, expected)
