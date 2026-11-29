from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal

from asgiref.sync import async_to_sync
from django.test import TestCase
from freezegun import freeze_time
from parameterized import parameterized

from account.models import AccountMovement, Expense
from account.schemas import AccountMovementUpdateSchema, ExpenseUpdateSchema
from account.services import AccountMovementService, ExpenseService
from core.schemas import ModelSchema
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from payment.models import Payment
from payment.schemas import PaymentCreateSchema
from payment.services import PaymentService

from account.tests.test_services.common_account import ACCOUNT_SHIRE_ID
from account.tests.test_services.common_account_category import CATEGORY_GENERAL_ID, CATEGORY_SHIRE_ID
from account.tests.test_services.common_account_movement import CONTACT_LOBELIA_ID, NOW
from account.tests.test_services.common_expense import EXPENSE_ALE_ID, EXPENSE_PIPEWEED_ID
from payment.tests.test_services.common_payment import METHOD_BANK_ID, PaymentServiceCommonMixin

NOW_DATETIME = datetime(2026, 10, 15, 10, 0, tzinfo=dt_timezone.utc)

# SHIRE before any payment: the ledger of `common_account_movement`.
SHIRE_TOTALS = ("-100.50", "150.00", "49.50")


class PaymentInput(ModelSchema):
    """The payment fields a document's routes accept: the target ones are
    forced by `payment_register`. Any schema will do for the service; this one
    stands for the API's, declared in `account.schemas` with the routes."""

    class Meta:
        model = Payment
        fields = ["date", "amount", "currency_code", "direction", "payment_method", "reference"]
        optional_fields = "__all__"


@freeze_time(NOW)
class ExpensePaymentServiceTest(PaymentServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ The payments of an expense, through `ExpenseService.payment_read`,
    `payment_register`, `payment_update` and `payment_cancel`: done payments
    only, the rules of an expense, and the account movement each books -- with what follows from it: the
    paid amount and status of the expense, the totals of its account.

    No access rules tests: no `BaseRule` is registered for `Expense` nor
    `Payment`.
    """

    payload = {"date": "2026-10-10", "amount": "30.00", "payment_method": METHOD_BANK_ID, "reference": "TRF-1"}

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ExpenseService, user=self.user_frodon)

    # ------------------------------------------
    # Read
    # ------------------------------------------

    def test_read(self):
        with freeze_time("2026-10-14 08:00:00"):
            first = self._register()
        second = self._register(reference="TRF-2")
        # Another expense's, and one of this expense not done: not listed.
        self._register(expense_pk=EXPENSE_ALE_ID, amount="5.00")
        self._payment_not_done()

        queryset = async_to_sync(self.service.payment_read)(EXPENSE_PIPEWEED_ID)

        # The latest first: same date, created later.
        self.assertEqual(list(queryset.values_list("pk", flat=True)), [second.pk, first.pk])

    def test_read_unknown_expense(self):
        with self.assertRaises(Expense.DoesNotExist):
            async_to_sync(self.service.payment_read)("01JV0000000000000000000099")

    # ------------------------------------------
    # Register
    # ------------------------------------------

    def test_register_defaults_from_the_expense(self):
        payment = self._register()

        payment = Payment.objects.get(pk=payment.pk)
        self.assertEqual(
            (payment.target_type, payment.expense_id, payment.direction, payment.currency_code, payment.contact_id),
            ("expense", EXPENSE_PIPEWEED_ID, "outgoing", "EUR", self.contact_tobold.pk),
        )
        # Registered done, whatever the input.
        self.assertEqual((payment.state, payment.done_date), ("done", NOW_DATETIME))

    def test_register_books_a_movement(self):
        payment = self._register()

        movement = Payment.objects.get(pk=payment.pk).account_movement
        self.assertEqual(
            (
                movement.account_id, movement.amount, movement.date, movement.name, movement.reference,
                movement.contact_id, movement.category_id, movement.origin_type, movement.expense_id,
            ),
            (
                ACCOUNT_SHIRE_ID, Decimal("-30.00"), date(2026, 10, 10), "Payment TRF-1 - EXP/2026/00001",
                # The default category of the expense.
                "EXP/2026/00001", self.contact_tobold.pk, CATEGORY_SHIRE_ID, "expense", EXPENSE_PIPEWEED_ID,
            ),
        )
        self.assertExpense(EXPENSE_PIPEWEED_ID, "30.00", "70.00", "partially_paid")
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, "-130.50", "150.00", "19.50")

    def test_register_partial_payments(self):
        self._register()
        self.assertExpense(EXPENSE_PIPEWEED_ID, "30.00", "70.00", "partially_paid")

        self._register(amount="70.00", reference="TRF-2")
        self.assertExpense(EXPENSE_PIPEWEED_ID, "100.00", "0.00", "paid")
        self.assertEqual(AccountMovement.objects.filter(expense_id=EXPENSE_PIPEWEED_ID).count(), 2)
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, "-200.50", "150.00", "-50.50")

    @parameterized.expand(
        [
            ("an incoming payment", {"direction": "incoming"}, ["direction"]),
            ("another currency", {"currency_code": "USD"}, ["currency_code"]),
            ("more than due", {"amount": "100.01"}, ["amount"]),
        ]
    )
    def test_register_invalid(self, label, extra, fields):
        with self.assertRaises(ServiceValidationMultiError) as context:
            self._register(**extra)

        self.assertEqual(list(context.exception.dict()[0]), fields)
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(AccountMovement.objects.filter(origin_type__isnull=False).exists())

    def test_register_in_the_currency_of_the_expense(self):
        # ALE is in USD: the default follows it.
        payment = self._register(expense_pk=EXPENSE_ALE_ID, amount="10.00")
        self.assertEqual(Payment.objects.get(pk=payment.pk).currency_code, "USD")

    def test_register_unknown_expense(self):
        with self.assertRaises(Expense.DoesNotExist):
            self._register(expense_pk="01JV0000000000000000000099")
        self.assertFalse(Payment.objects.exists())

    # ------------------------------------------
    # Update
    # ------------------------------------------

    def test_update_payment_not_done(self):
        # Out of reach here, whoever wrote it: only the done payments are.
        payment = self._payment_not_done()

        count, _queryset = self._update(payment.pk, amount="1.00")

        self.assertEqual(count, 0)
        self.assertEqual(Payment.objects.get(pk=payment.pk).amount, Decimal("30.00"))

    def test_update_rewrites_the_movement(self):
        payment = self._register()
        movement_id = Payment.objects.get(pk=payment.pk).account_movement_id

        self._update(payment.pk, amount="45.00", date="2026-10-12", reference="TRF-1b")

        # The name, written at booking, is the movement's own since.
        movement = AccountMovement.objects.get(pk=movement_id)
        self.assertEqual(
            (movement.amount, movement.date, movement.name),
            (Decimal("-45.00"), date(2026, 10, 12), "Payment TRF-1 - EXP/2026/00001"),
        )
        self.assertExpense(EXPENSE_PIPEWEED_ID, "45.00", "55.00", "partially_paid")
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, "-145.50", "150.00", "4.50")

    def test_update_its_own_share_is_due_again(self):
        # 30 already paid by this payment: it may grow to the whole 100.
        payment = self._register()
        self._update(payment.pk, amount="100.00")
        self.assertExpense(EXPENSE_PIPEWEED_ID, "100.00", "0.00", "paid")

        with self.assertRaises(ServiceValidationMultiError) as context:
            self._update(payment.pk, amount="100.01")
        self.assertEqual(list(context.exception.dict()[payment.pk]), ["amount"])

    def test_update_payment_of_another_expense(self):
        # Filtered on the expense of the path: the payment is not found there.
        payment = self._register()

        count, _queryset = self._update(payment.pk, expense_pk=EXPENSE_ALE_ID, amount="1.00")

        self.assertEqual(count, 0)
        self.assertEqual(Payment.objects.get(pk=payment.pk).amount, Decimal("30.00"))

    # ------------------------------------------
    # Cancel
    # ------------------------------------------

    def test_cancel(self):
        payment = self._register()
        movement_id = Payment.objects.get(pk=payment.pk).account_movement_id

        self.assertEqual(async_to_sync(self.service.payment_cancel)(EXPENSE_PIPEWEED_ID, payment.pk), 1)

        # Kept, as a trace, but cancelled: its movement goes, the expense drops back.
        payment = Payment.objects.get(pk=payment.pk)
        self.assertEqual((payment.state, payment.done_date, payment.account_movement_id), ("cancelled", None, None))
        self.assertFalse(AccountMovement.objects.filter(pk=movement_id).exists())
        self.assertExpense(EXPENSE_PIPEWEED_ID, "0", "100.00", "not_paid")
        self.assertAccountTotals(ACCOUNT_SHIRE_ID, *SHIRE_TOTALS)
        # And out of the expense's payments.
        self.assertFalse(async_to_sync(self.service.payment_read)(EXPENSE_PIPEWEED_ID).exists())

    @parameterized.expand([("of another expense", EXPENSE_ALE_ID, True), ("not done", EXPENSE_PIPEWEED_ID, False)])
    def test_cancel_out_of_reach(self, label, expense_pk, done):
        payment = self._register() if done else self._payment_not_done()
        state = Payment.objects.get(pk=payment.pk).state

        self.assertEqual(async_to_sync(self.service.payment_cancel)(expense_pk, payment.pk), 0)

        self.assertEqual(Payment.objects.get(pk=payment.pk).state, state)

    # ------------------------------------------
    # The booked movement, and the expense
    # ------------------------------------------

    def test_booked_movement_keeps_its_edits(self):
        # Its name, contact and category are the movement's once booked: a later
        # write of the payment rewrites what the payment owns, and leaves them be.
        payment = self._register()
        movement_id = Payment.objects.get(pk=payment.pk).account_movement_id
        movement_service = self.get_service(AccountMovementService, user=self.user_frodon)
        async_to_sync(movement_service.update)(
            {"id": movement_id},
            AccountMovementUpdateSchema(
                name="Old Toby, autumn", contact=CONTACT_LOBELIA_ID, category=CATEGORY_GENERAL_ID
            ),
        )

        self._update(payment.pk, amount="45.00", reference="TRF-1b")

        movement = AccountMovement.objects.get(pk=movement_id)
        self.assertEqual(
            (movement.name, movement.contact_id, movement.category_id, movement.amount),
            ("Old Toby, autumn", CONTACT_LOBELIA_ID, CATEGORY_GENERAL_ID, Decimal("-45.00")),
        )

    def test_booked_movement_keeps_its_category(self):
        # The default of the expense applies to the movements booked from then on:
        # one already booked keeps the category it has.
        payment = self._register()
        expense_service = self.get_service(ExpenseService, user=self.user_frodon)
        async_to_sync(expense_service.update)(
            {"id": EXPENSE_PIPEWEED_ID}, ExpenseUpdateSchema(category=CATEGORY_GENERAL_ID)
        )
        self._update(payment.pk, amount="45.00")
        second = self._register(amount="10.00", reference="TRF-2")

        self.assertEqual(Payment.objects.get(pk=payment.pk).account_movement.category_id, CATEGORY_SHIRE_ID)
        self.assertEqual(Payment.objects.get(pk=second.pk).account_movement.category_id, CATEGORY_GENERAL_ID)

    def test_expense_with_payments_is_protected(self):
        self._register()

        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.delete)({"id": EXPENSE_PIPEWEED_ID})
        self.assertEqual(context.exception.code, "protected_error")

    # Utils

    def _register(self, expense_pk=EXPENSE_PIPEWEED_ID, **extra):
        return async_to_sync(self.service.payment_register)(expense_pk, PaymentInput(**{**self.payload, **extra}))

    def _payment_not_done(self):
        """A pending payment of the expense, written past its routes."""
        [payment] = async_to_sync(self.get_service(PaymentService, user=self.user_frodon).create)([
            PaymentCreateSchema(
                **self.payload, direction="outgoing", state="pending", target_type="expense",
                expense=EXPENSE_PIPEWEED_ID,
            )
        ])
        return payment

    def _update(self, pk, expense_pk=EXPENSE_PIPEWEED_ID, **values):
        return async_to_sync(self.service.payment_update)(expense_pk, pk, PaymentInput(**values))

    def assertExpense(self, pk, paid, residual, status):
        expense = Expense.objects.get(pk=pk)
        self.assertEqual(
            (expense.amount_paid, expense.amount_residual, expense.payment_status),
            (Decimal(paid), Decimal(residual), status),
        )
