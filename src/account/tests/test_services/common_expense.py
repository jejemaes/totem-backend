from decimal import Decimal

from account.models import Expense

from account.tests.test_services.common_account_movement import (
    LEDGER_DATE,
    AccountMovementServiceCommonMixin,
)

EXPENSE_PIPEWEED_ID = "01JV0000000000000000000001"
EXPENSE_ALE_ID = "01JV0000000000000000000002"


class ExpenseServiceCommonMixin(AccountMovementServiceCommonMixin):
    """ Two done expenses, on top of the ledger, both on `LEDGER_DATE`:

        EXP/2026/00001  Pipe-weed  Tobold   SHIRE  100.00 EUR  (OLD-TOBY-7)  category SHIRE
        EXP/2026/00002  Ale        Lobelia  BREE    40.00 USD                no category

    Done, so that they can be paid, but without the movement `confirm` would book:
    the ledger stays the one of `common_account_movement`. No payment: the
    `payment` app adds them. Data only.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.expense_pipeweed, cls.expense_ale = Expense.objects.bulk_create([
            Expense(
                id=EXPENSE_PIPEWEED_ID, name="Pipe-weed", reference="OLD-TOBY-7", date=LEDGER_DATE, status="done",
                contact=cls.contact_tobold, account=cls.account_shire, category=cls.category_shire,
                amount_subtotal=Decimal("100.00"),
            ),
            Expense(
                id=EXPENSE_ALE_ID, name="Ale", date=LEDGER_DATE, status="done", contact=cls.contact_lobelia,
                account=cls.account_bree, amount_subtotal=Decimal("40.00"), currency_code="USD",
            ),
        ])
        Expense.objects.refresh_computed()
