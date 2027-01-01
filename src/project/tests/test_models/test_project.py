from datetime import datetime, timezone
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from parameterized import parameterized

from account.models import Account, Budget, Expense
from project.models import Project

OCT_1 = datetime(2026, 10, 1, tzinfo=timezone.utc)
OCT_2 = datetime(2026, 10, 2, tzinfo=timezone.utc)


class TestProjectModel(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.project = Project.objects.create(code="RING", name="Quest of the Ring")

    @parameterized.expand([("RING-2",), ("GONDOR_01",), ("A",), ("9",)])
    def test_code_format_accepted(self, code):
        Project.objects.create(name=f"Project {code}", code=code)

    @parameterized.expand([("ring",), ("RING 2",), ("RÏNG",), ("",), ("A.B",)])
    def test_code_format_refused(self, code):
        # The ORM side of the rule, the format of an account code: the regex
        # validator only guards the schemas.
        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.create(name=f"Project {code}", code=code)

    @parameterized.expand([({"name": "Quest of the Ring", "code": "OTHER"},), ({"name": "Other", "code": "RING"},)])
    def test_name_and_code_are_unique(self, values):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.create(**values)

    @parameterized.expand(
        [
            ("the same moment", OCT_1, OCT_1, True),
            ("after", OCT_1, OCT_2, True),
            ("no start", None, OCT_1, True),
            ("no end", OCT_1, None, True),
            ("before", OCT_2, OCT_1, False),
        ]
    )
    def test_dates_order(self, label, date_start, date_end, valid):
        def create():
            Project.objects.create(name="Siege", code="SIEGE", date_start=date_start, date_end=date_end)

        if valid:
            create()
        else:
            with self.assertRaises(IntegrityError), transaction.atomic():
                create()

    def test_status_defaults_to_created(self):
        self.assertEqual((self.project.status, self.project.date_start, self.project.date_end), ("created", None, None))

    def test_project_with_account_is_protected(self):
        # Archived, never deleted: the account says so should one try.
        Account.objects.create(code="RING", name="Quest of the Ring", project=self.project)

        with self.assertRaises(ProtectedError):
            self.project.delete()

    def test_one_account_per_project(self):
        Account.objects.create(code="RING", name="Quest of the Ring", project=self.project)

        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.create(code="RING-2", name="Quest of the Ring, again", project=self.project)

    def test_queryset_update_stamps_update_date(self):
        update_date = self.project.update_date

        Project.objects.filter(pk=self.project.pk).update(note="<p>Fly</p>")

        self.project.refresh_from_db()
        self.assertGreater(self.project.update_date, update_date)

    # ------------------------------------------
    # Virtual computed fields
    # ------------------------------------------

    def test_totals_read_the_budget_and_the_account(self):
        account = Account.objects.create(code="RING", name="Quest of the Ring", project=self.project)
        Account.objects.filter(pk=account.pk).update(total_credit=Decimal("10.00"), total_debit=Decimal("-2.50"))
        Budget.objects.create(name="Quest of the Ring", account=account, project=self.project)
        Budget.objects.filter(project=self.project).update(total_planned_amount=Decimal("-40.00"))
        other = Project.objects.create(code="GONDOR", name="Siege of Gondor")

        # One read per total, whatever the number of projects.
        with self.assertNumQueries(3):
            projects = {
                project.pk: (project.total_planned_amount, project.total_practical_amount)
                for project in Project.objects.with_computed("total_planned_amount", "total_practical_amount")
            }

        self.assertEqual(
            projects,
            {self.project.pk: (Decimal("-40.00"), Decimal("7.50")), other.pk: (None, None)},
        )

    def test_expense_count(self):
        account = Account.objects.create(code="RING", name="Quest of the Ring", project=self.project)
        Expense.objects.bulk_create([
            Expense(name="Lembas", account=account, amount_subtotal=Decimal("10.00")),
            Expense(name="Rope", account=account, amount_subtotal=Decimal("5.00")),
        ])
        other = Project.objects.create(code="GONDOR", name="Siege of Gondor")

        # One grouped read, whatever the number of projects.
        with self.assertNumQueries(2):
            counts = {project.pk: project.expense_count for project in Project.objects.with_computed("expense_count")}

        # Zero without an account, not None.
        self.assertEqual(counts, {self.project.pk: 2, other.pk: 0})
