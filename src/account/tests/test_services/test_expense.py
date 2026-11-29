from datetime import date
from decimal import Decimal

from asgiref.sync import async_to_sync
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from freezegun import freeze_time
from parameterized import parameterized

from account.models import Expense
from account.schemas import ExpenseCreateSchema, ExpenseUpdateSchema
from account.services import ExpenseService
from core.services.exceptions import ServiceValidationMultiError
from core.testing import MediaRootTestMixin, ServiceTestCaseMixin

from account.tests.test_services.common_account import ACCOUNT_BREE_ID
from account.tests.test_services.common_account_category import (
    CATEGORY_BREE_ID,
    CATEGORY_GENERAL_ID,
    CATEGORY_SHIRE_ID,
)
from account.tests.test_services.common_account_movement import CONTACT_TOBOLD_ID, NOW
from account.tests.test_services.common_expense import (
    EXPENSE_ALE_ID,
    EXPENSE_PIPEWEED_ID,
    ExpenseServiceCommonMixin,
)


@freeze_time(NOW)
class ExpenseServiceTest(ExpenseServiceCommonMixin, MediaRootTestMixin, ServiceTestCaseMixin, TestCase):
    """ `ExpenseService`: the number, the file and its mimetype, the business
    rules. The paid amounts are tested with the payments, in `payment`.

    No access rules tests: no `BaseRule` is registered for `Expense`.
    """

    payload_create = {
        "date": "2026-10-01",
        "contact": CONTACT_TOBOLD_ID,
        "account": ACCOUNT_BREE_ID,
        "amount_total": "12.50",
    }

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ExpenseService, user=self.user_frodon)

    # ------------------------------------------
    # Create
    # ------------------------------------------

    @parameterized.expand(
        [
            ("no file", None, None),
            ("a pdf", SimpleUploadedFile("bill.pdf", b"%PDF-1.4", content_type="application/pdf"), "application/pdf"),
            ("an image", SimpleUploadedFile("bill.png", b"\x89PNG", content_type="image/png"), "image/png"),
        ]
    )
    def test_create(self, label, upload, mimetype):
        [expense] = async_to_sync(self.service.create)(
            [ExpenseCreateSchema(**self.payload_create, file_content=upload)]
        )

        expense = Expense.objects.get(pk=expense.pk)
        self.assertEqual(expense.number, "EXP/2026/00003")
        self.assertEqual(expense.file_mimetype, mimetype)
        self.assertEqual(bool(expense.file_content), upload is not None)
        self.assertEqual(expense.currency_code, "EUR")
        self.assertEqual(
            (expense.amount_paid, expense.amount_residual, expense.payment_status),
            (Decimal("0"), Decimal("12.50"), "not_paid"),
        )

    @parameterized.expand(
        [
            ("a text file", {"file_content": SimpleUploadedFile("bill.txt", b"owed")}, "file_content"),
            ("an svg", {"file_content": SimpleUploadedFile("bill.svg", b"<svg/>")}, "file_content"),
            ("in the future", {"date": "2026-10-16"}, "date"),
            ("a zero total", {"amount_total": "0"}, "amount_total"),
            ("a negative total", {"amount_total": "-1"}, "amount_total"),
            # The expense is on BREE.
            ("a category of another account", {"category": CATEGORY_SHIRE_ID}, "category"),
        ]
    )
    def test_create_invalid(self, label, extra, field):
        with self.assertRaises(ServiceValidationMultiError) as context:
            async_to_sync(self.service.create)([ExpenseCreateSchema(**{**self.payload_create, **extra})])

        self.assertEqual(list(context.exception.dict()[0]), [field])
        self.assertEqual(Expense.objects.count(), 2)

    @parameterized.expand(
        [
            ("a general category", CATEGORY_GENERAL_ID),
            ("a category of its account", CATEGORY_BREE_ID),
        ]
    )
    def test_create_with_category(self, label, category_pk):
        [expense] = async_to_sync(self.service.create)(
            [ExpenseCreateSchema(**self.payload_create, category=category_pk)]
        )

        self.assertEqual(Expense.objects.get(pk=expense.pk).category_id, category_pk)

    # ------------------------------------------
    # Update
    # ------------------------------------------

    def test_update(self):
        count, _queryset = async_to_sync(self.service.update)(
            {"id": EXPENSE_ALE_ID}, ExpenseUpdateSchema(amount_total="30.00", due_date="2026-11-30")
        )

        self.assertEqual(count, 1)
        expense = Expense.objects.get(pk=EXPENSE_ALE_ID)
        self.assertEqual((expense.amount_total, expense.due_date), (Decimal("30.00"), date(2026, 11, 30)))
        # Generated: follows the total in the very UPDATE.
        self.assertEqual(expense.amount_residual, Decimal("30.00"))
        # The number is not written by an update.
        self.assertEqual(expense.number, "EXP/2026/00002")

    @parameterized.expand(
        [
            # Pipe-weed is on SHIRE, in the SHIRE category.
            ("a general category", {"category": CATEGORY_GENERAL_ID}, None),
            ("no category", {"category": None}, None),
            ("a category of another account", {"category": CATEGORY_BREE_ID}, "category"),
            # The category stays, the account changes under it.
            ("another account under its category", {"account": ACCOUNT_BREE_ID}, "category"),
            ("both together", {"account": ACCOUNT_BREE_ID, "category": CATEGORY_BREE_ID}, None),
        ]
    )
    def test_update_category(self, label, payload, error_field):
        before = Expense.objects.values("account_id", "category_id").get(pk=EXPENSE_PIPEWEED_ID)

        if error_field is None:
            async_to_sync(self.service.update)({"id": EXPENSE_PIPEWEED_ID}, ExpenseUpdateSchema(**payload))
            after = Expense.objects.values("account_id", "category_id").get(pk=EXPENSE_PIPEWEED_ID)
            self.assertEqual(after, {**before, **{f"{name}_id": value for name, value in payload.items()}})
        else:
            with self.assertRaises(ServiceValidationMultiError) as context:
                async_to_sync(self.service.update)({"id": EXPENSE_PIPEWEED_ID}, ExpenseUpdateSchema(**payload))
            self.assertEqual(list(context.exception.dict()[EXPENSE_PIPEWEED_ID]), [error_field])
            self.assertEqual(Expense.objects.values("account_id", "category_id").get(pk=EXPENSE_PIPEWEED_ID), before)
