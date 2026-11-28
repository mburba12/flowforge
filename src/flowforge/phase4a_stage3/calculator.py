from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

MONEY = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class PayrollResult:
    gross_pay: Decimal
    pretax_deductions: Decimal
    taxable_wages: Decimal
    employee_taxes: Decimal
    posttax_deductions: Decimal
    net_pay: Decimal
    employer_taxes: Decimal


def calculate_payroll(
    regular_hours: Decimal,
    overtime_hours: Decimal,
    hourly_rate: Decimal,
    bonus: Decimal,
    pretax_deductions: Decimal,
    posttax_deductions: Decimal,
    employee_tax_rate: Decimal,
    employer_tax_rate: Decimal,
) -> PayrollResult:
    def cents(value: Decimal) -> Decimal:
        return value.quantize(MONEY, rounding=ROUND_HALF_UP)

    # Round every component first, then derive net pay from the rounded amounts, so that
    # gross = employee taxes + deductions + net to the cent (the posted journal balances).
    regular = regular_hours * hourly_rate
    overtime = overtime_hours * hourly_rate * Decimal("1.5")
    gross = cents(regular + overtime + bonus)
    pretax = cents(pretax_deductions)
    posttax = cents(posttax_deductions)
    taxable = max(gross - pretax, Decimal("0"))
    employee_tax = cents(taxable * employee_tax_rate)
    employer_tax = cents(taxable * employer_tax_rate)
    net = gross - pretax - employee_tax - posttax
    if net < 0:
        raise ValueError("Payroll deductions exceed gross pay")
    return PayrollResult(gross, pretax, taxable, employee_tax, posttax, net, employer_tax)
