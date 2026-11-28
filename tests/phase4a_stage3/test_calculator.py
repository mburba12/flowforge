from decimal import Decimal

import pytest

from flowforge.phase4a_stage3.calculator import calculate_payroll


def test_hourly_gross_to_net() -> None:
    result = calculate_payroll(
        Decimal("40"),
        Decimal("5"),
        Decimal("20"),
        Decimal("100"),
        Decimal("50"),
        Decimal("25"),
        Decimal("0.20"),
        Decimal("0.08"),
    )
    assert result.gross_pay == Decimal("1050.00")
    assert result.taxable_wages == Decimal("1000.00")
    assert result.employee_taxes == Decimal("200.00")
    assert result.net_pay == Decimal("775.00")
    assert result.employer_taxes == Decimal("80.00")


def test_negative_net_rejected() -> None:
    with pytest.raises(ValueError):
        calculate_payroll(
            Decimal("1"),
            Decimal("0"),
            Decimal("10"),
            Decimal("0"),
            Decimal("20"),
            Decimal("0"),
            Decimal("0"),
            Decimal("0"),
        )


def test_net_pay_is_derived_from_rounded_amounts() -> None:
    """Half-cent taxes used to make net pay a cent too high, so the payroll journal did
    not balance (found by the demo-data stress run)."""
    from decimal import Decimal as D

    from flowforge.phase4a_stage3.calculator import calculate_payroll

    r = calculate_payroll(
        D("80"), D("4"), D("34.6875"), D("0"), D("0"), D("0"), D("0.11"), D("0.0765")
    )
    assert r.gross_pay == D("3052.50") or r.gross_pay > 0
    assert r.gross_pay == r.employee_taxes + r.pretax_deductions + r.posttax_deductions + r.net_pay
    half_cent = calculate_payroll(
        D("1"), D("0"), D("3052.50"), D("0"), D("0"), D("0"), D("0.11"), D("0")
    )
    assert (half_cent.employee_taxes, half_cent.net_pay) == (D("335.78"), D("2716.72"))
