from decimal import Decimal

from asgiref.sync import async_to_sync
from django.test import TestCase
from freezegun import freeze_time
from parameterized import parameterized

from account.models import AccountMovement, Expense
from account.schemas import ExpenseFilterSchema
from account.services import ExpenseService
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from payment.models import Payment

from account.tests.test_services.common_account import ACCOUNT_SHIRE_ID
from account.tests.test_services.common_account_category import CATEGORY_SHIRE_ID
from account.tests.test_services.common_account_movement import LEDGER_DATE, NOW
from account.tests.test_services.common_expense import EXPENSE_ALE_ID, EXPENSE_PIPEWEED_ID
from payment.tests.test_services.common_payment import PaymentServiceCommonMixin

EXPENSE_MUSHROOMS_ID = "01JV0000000000000000000003"
EXPENSE_SCAN_ID = "01JV0000000000000000000004"

# SHIRE before any confirm: the ledger of `common_account_movement`.
SHIRE_TOTALS = ("-100.50", "150.00", "49.50")


@freeze_time(NOW)
class ExpenseStatusServiceTest(PaymentServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `ExpenseService.confirm`, `reset` and `cancel`: the statuses each is
    reached from, the fields a confirm requires, the movement it books and the
    other two delete, the payments that hold back a reset or a cancel. All or
    nothing, on a selection that cannot be empty.

    On top of the two done expenses of `common_expense` (which booked no movement:
    data only), two drafts:

        EXP/2026/00003  Mushrooms  Tobold  SHIRE  25.00 EUR  category SHIRE
        EXP/2026/00004             nothing else: a scan, captured before reading

    No access rules tests: no `BaseRule` is registered for `Expense`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Expense.objects.bulk_create([
            Expense(
                id=EXPENSE_MUSHROOMS_ID, name="Mushrooms", date=LEDGER_DATE, contact=cls.contact_tobold,
                account=cls.account_shire, category=cls.category_shire, amount_subtotal=Decimal("25.00"),
            ),
            Expense(id=EXPENSE_SCAN_ID),
        ])
        Expense.objects.refresh_computed()

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ExpenseService, user=self.user_frodon)

    # ------------------------------------------
    # Confirm
    # ------------------------------------------

    def test_confirm(self):
        # Lock the rows, check their payments: none for a confirm; update the
        # status, book the movements, refresh what reads them (the account
        # totals, the budget positions).
        with self.assertNumQueries(11):
            count = async_to_sync(self.service.confirm)({"id": EXPENSE_MUSHROOMS_ID})

        self.assertEqual(count, 1)
        self.assertEqual(Expense.objects.get(pk=EXPENSE_MUSHROOMS_ID).status, "done")
        movement = AccountMovement.objects.get(expense_id=EXPENSE_MUSHROOMS_ID)
        self.assertEqual(
            (
                movement.account_id, movement.amount, movement.date, movement.name, movement.reference,
                movement.contact_id, movement.category_id, movement.origin_type,
            ),
            (
                ACCOUNT_SHIRE_ID, Decimal("-25.00"), LEDGER_DATE, "EXP/2026/00003 - Mushrooms", "EXP/2026/00003",
                self.contact_tobold.pk, CATEGORY_SHIRE_ID, "expense",
            ),
        )
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, "-125.50", "150.00", "24.50")

    def test_confirm_missing_fields(self):
        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.confirm)({"id": EXPENSE_SCAN_ID})

        self.assertEqual(
            set(context.exception.dict()[EXPENSE_SCAN_ID]), {"name", "date", "contact", "account", "amount_subtotal"}
        )
        self.assertEqual(Expense.objects.get(pk=EXPENSE_SCAN_ID).status, "draft")

    @parameterized.expand([("done", EXPENSE_PIPEWEED_ID, "done"), ("cancelled", EXPENSE_ALE_ID, "cancelled")])
    def test_confirm_refused(self, label, pk, status):
        Expense.objects.filter(pk=pk).update(status=status)

        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.confirm)({"id": pk})

        self.assertEqual(context.exception.dict(), {pk: {"__all__": ["Only a draft expense can be confirmed."]}})
        self.assertEqual(Expense.objects.get(pk=pk).status, status)
        self.assertFalse(AccountMovement.objects.filter(expense_id=pk).exists())

    def test_confirm_all_or_nothing(self):
        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.confirm)({"id__in": [EXPENSE_MUSHROOMS_ID, EXPENSE_SCAN_ID]})

        # Only the one refused is reported; the other is not confirmed either.
        self.assertEqual(list(context.exception.dict()), [EXPENSE_SCAN_ID])
        self.assertEqual(Expense.objects.get(pk=EXPENSE_MUSHROOMS_ID).status, "draft")
        self.assertFalse(AccountMovement.objects.filter(origin_type__isnull=False).exists())
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, *SHIRE_TOTALS)

    # ------------------------------------------
    # Reset
    # ------------------------------------------

    def test_reset(self):
        async_to_sync(self.service.confirm)({"id": EXPENSE_MUSHROOMS_ID})

        count = async_to_sync(self.service.reset)({"id": EXPENSE_MUSHROOMS_ID})

        self.assertEqual(count, 1)
        self.assertEqual(Expense.objects.get(pk=EXPENSE_MUSHROOMS_ID).status, "draft")
        self.assertFalse(AccountMovement.objects.filter(expense_id=EXPENSE_MUSHROOMS_ID).exists())
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, *SHIRE_TOTALS)

    @parameterized.expand([("draft", EXPENSE_MUSHROOMS_ID, "draft"), ("cancelled", EXPENSE_ALE_ID, "cancelled")])
    def test_reset_refused(self, label, pk, status):
        Expense.objects.filter(pk=pk).update(status=status)

        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.reset)({"id": pk})

        self.assertEqual(
            context.exception.dict(), {pk: {"__all__": ["Only a confirmed expense can be reset to draft."]}}
        )
        self.assertEqual(Expense.objects.get(pk=pk).status, status)

    # ------------------------------------------
    # Cancel
    # ------------------------------------------

    @parameterized.expand([("a draft", False), ("a done one", True)])
    def test_cancel(self, label, confirmed):
        if confirmed:
            async_to_sync(self.service.confirm)({"id": EXPENSE_MUSHROOMS_ID})

        count = async_to_sync(self.service.cancel)({"id": EXPENSE_MUSHROOMS_ID})

        self.assertEqual(count, 1)
        self.assertEqual(Expense.objects.get(pk=EXPENSE_MUSHROOMS_ID).status, "cancelled")
        self.assertFalse(AccountMovement.objects.filter(expense_id=EXPENSE_MUSHROOMS_ID).exists())
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, *SHIRE_TOTALS)

    def test_cancel_refused(self):
        Expense.objects.filter(pk=EXPENSE_ALE_ID).update(status="cancelled")

        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.cancel)({"id": EXPENSE_ALE_ID})

        self.assertEqual(context.exception.dict(), {EXPENSE_ALE_ID: {"__all__": ["This expense is already cancelled."]}})

    # ------------------------------------------
    # Payments
    # ------------------------------------------

    @parameterized.expand(
        [
            (f"{action}, a {state} payment", action, state)
            for action in ("reset", "cancel")
            for state in ("draft", "pending", "done", "cancelled")
        ]
    )
    def test_payments_hold_back(self, label, action, state):
        # Only a cancelled payment lets the expense go.
        Payment.objects.create(
            date=LEDGER_DATE, amount=Decimal("10.00"), direction="outgoing", state=state,
            payment_method=self.method_bank, target_type="expense", expense_id=EXPENSE_PIPEWEED_ID,
        )
        allowed = state == "cancelled"

        if allowed:
            async_to_sync(getattr(self.service, action))({"id": EXPENSE_PIPEWEED_ID})
        else:
            with self.assertRaises(ServiceValidationMultiError) as context:
                async_to_sync(getattr(self.service, action))({"id": EXPENSE_PIPEWEED_ID})
            self.assertEqual(
                context.exception.dict(),
                {EXPENSE_PIPEWEED_ID: {"__all__": ["Cancel the payments of the expense first."]}},
            )

        expected = {"reset": "draft", "cancel": "cancelled"}[action] if allowed else "done"
        self.assertEqual(Expense.objects.get(pk=EXPENSE_PIPEWEED_ID).status, expected)

    # ------------------------------------------
    # Selection
    # ------------------------------------------

    @parameterized.expand(
        [
            ("an empty dict", {}),
            ("an empty filter schema", ExpenseFilterSchema()),
            # Set, but filtering on nothing: as absent.
            ("an empty id list", ExpenseFilterSchema(id="")),
        ]
    )
    def test_empty_selection(self, label, filters):
        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.cancel)(filters)

        self.assertEqual(context.exception.code, "invalid_filters")
        self.assertFalse(Expense.objects.filter(status="cancelled").exists())

    @parameterized.expand(
        [
            ("by id", {"id": f"{EXPENSE_MUSHROOMS_ID},{EXPENSE_SCAN_ID}"}, [EXPENSE_MUSHROOMS_ID, EXPENSE_SCAN_ID]),
            ("by status", {"status": "draft"}, [EXPENSE_MUSHROOMS_ID, EXPENSE_SCAN_ID]),
            ("by account", {"account": ACCOUNT_SHIRE_ID, "status": "draft"}, [EXPENSE_MUSHROOMS_ID]),
            ("matching nothing", {"date_from": "2027-01-01"}, []),
        ]
    )
    def test_filter_schema(self, label, filters, expected_pks):
        count = async_to_sync(self.service.cancel)(ExpenseFilterSchema(**filters))

        self.assertEqual(count, len(expected_pks))
        self.assertEqual(
            sorted(Expense.objects.filter(status="cancelled").values_list("pk", flat=True)), expected_pks
        )
