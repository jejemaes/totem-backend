from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase

from account.models import Expense

from account.tests.test_services.common_expense import ExpenseServiceCommonMixin


class ExpenseModelTest(ExpenseServiceCommonMixin, TestCase):
    """ What `Expense` holds on every write path: its number, its constraints, its
    payment status before any payment. """

    def test_number_follows_the_year(self):
        self.assertEqual(self.expense_pipeweed.number, "EXP/2026/00001")
        self.assertEqual(self.expense_ale.number, "EXP/2026/00002")

        expenses = Expense.objects.bulk_create([
            self._expense(date(2026, 1, 3)),
            self._expense(date(2025, 12, 31)),
            self._expense(date(2026, 11, 1)),
        ])
        # Each year counts on its own; within one, in the order of the batch.
        self.assertEqual(
            [i.number for i in expenses], ["EXP/2026/00003", "EXP/2025/00001", "EXP/2026/00004"]
        )

    def test_number_on_save(self):
        # The admin writes through `save()`.
        expense = self._expense(date(2026, 2, 1))
        expense.save()
        self.assertEqual(expense.number, "EXP/2026/00003")

    def test_number_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Expense.objects.filter(pk=self.expense_ale.pk).update(number=self.expense_pipeweed.number)

    def test_amount_total_positive(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Expense.objects.filter(pk=self.expense_ale.pk).update(amount_subtotal=Decimal("0"))

    def test_amount_tax_positive(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Expense.objects.filter(pk=self.expense_ale.pk).update(amount_tax=Decimal("-1"))

    def test_amount_total_generated(self):
        # Whatever writes the row: PostgreSQL computes the total, and the amount
        # due with it, in the very UPDATE.
        Expense.objects.filter(pk=self.expense_pipeweed.pk).update(amount_tax=Decimal("20.00"))

        expense = Expense.objects.get(pk=self.expense_pipeweed.pk)
        self.assertEqual(
            (expense.amount_subtotal, expense.amount_tax, expense.amount_total, expense.amount_residual),
            (Decimal("100.00"), Decimal("20.00"), Decimal("120.00"), Decimal("120.00")),
        )

    def test_amount_total_without_subtotal(self):
        expense = Expense.objects.bulk_create([Expense(amount_tax=Decimal("5.00"))])[0]

        expense = Expense.objects.get(pk=expense.pk)
        self.assertEqual((expense.amount_total, expense.amount_residual), (None, None))

    def test_unpaid(self):
        expense = Expense.objects.get(pk=self.expense_pipeweed.pk)
        self.assertEqual(
            (expense.amount_paid, expense.amount_residual, expense.payment_status),
            (Decimal("0"), Decimal("100.00"), "not_paid"),
        )

    # Utils

    def _expense(self, day):
        return Expense(
            date=day, contact=self.contact_tobold, account=self.account_shire, amount_subtotal=Decimal("1"),
        )
