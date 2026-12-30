import pytest

from app.policy.limit_calc import emi, floor_to_step, present_value


def test_emi_known_value():
    # 100,000 at 12% over 12 months is the textbook 8,884.88
    assert emi(100_000, 12, 12) == pytest.approx(8884.88, abs=0.01)


def test_emi_amortises_to_zero():
    balance, pay = 1_000_000.0, emi(1_000_000, 25.5, 48)
    for _ in range(48):
        balance = balance * (1 + 0.255 / 12) - pay
    assert balance == pytest.approx(0, abs=0.01)


@pytest.mark.parametrize("rate", [0, 12, 25.5])
def test_pv_inverts_emi(rate):
    assert present_value(emi(750_000, rate, 36), rate, 36) == pytest.approx(750_000)


def test_non_positive_installment_supports_no_loan():
    assert present_value(-5_000, 25.5, 48) == 0
    assert present_value(0, 25.5, 48) == 0


def test_invalid_tenure():
    with pytest.raises(ValueError):
        emi(1000, 10, 0)


@pytest.mark.parametrize("amount,expected", [(149_999, 100_000), (150_000, 150_000), (49_999, 0), (-1, 0),
                                             (149_999.9999999, 150_000)])
def test_floor(amount, expected):
    assert floor_to_step(amount, 50_000) == expected
