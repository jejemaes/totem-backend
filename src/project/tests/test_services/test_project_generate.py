from asgiref.sync import async_to_sync
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from parameterized import parameterized

from account.models import Account, Budget
from document.models import DocumentFolder
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from project.models import Project
from project.schemas import ProjectCreateSchema, ProjectGenerateSchema
from project.services import ProjectService
from user.tests.test_services.common_user import USER_FRODON_ID, USER_GOLLUM_ID

from .common_project import ProjectServiceCommonMixin

INITIAL_PROJECT_COUNT = 3
INITIAL_ACCOUNT_COUNT = 3


class ProjectGenerateServiceTest(ProjectServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `ProjectService.generate`: `create`, plus the account `option_account`
    asks for, in one transaction. """

    payload = {"code": "ROHAN", "name": "Ride of the Rohirrim"}

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ProjectService, user=self.user_frodon)

    @parameterized.expand(
        [
            # The creation of `ProjectServiceTest`, then the account inserted and
            # its stored totals refreshed: the budgets reading it looked up, the
            # account read, its two totals summed and written.
            ("with an account", True, 16),
            ("without account", False, 9),
        ]
    )
    def test_generate(self, label, option_account, query_count):
        with self.assertNumQueries(query_count):
            project = async_to_sync(self.service.generate)(
                ProjectGenerateSchema(**self.payload, option_account=option_account)
            )

        self.assertEqual(
            Project.objects.filter(pk=project.pk).values_list("code", "name", "active").get(),
            ("ROHAN", "Ride of the Rohirrim", True),
        )
        self.assertEqual(str(Project.objects.get(pk=project.pk).user_id), USER_FRODON_ID)
        accounts = Account.objects.filter(project=project)
        if option_account:
            account = accounts.get()
            self.assertEqual((account.code, account.name, account.active), ("ROHAN", "Ride of the Rohirrim", True))
            # Stored totals refreshed: zero, never null.
            self.assertEqual((account.total_debit, account.total_credit, account.balance), (0, 0, 0))
        else:
            self.assertFalse(accounts.exists())

    def test_generate_does_not_leak_its_options(self):
        # The options travel in the context of a derived environment: a later
        # `create` of the same service generates nothing.
        async_to_sync(self.service.generate)(ProjectGenerateSchema(**self.payload, option_account=True))
        [project] = async_to_sync(self.service.create)([ProjectCreateSchema(code="ISEN", name="Isengard")])

        self.assertFalse(Account.objects.filter(project=project).exists())

    @parameterized.expand(
        [
            # Free among the projects, taken among the accounts.
            ("the code of an account", {"code": "SHIRE"}),
            ("the name of an account", {"name": "Bag End"}),
        ]
    )
    def test_generate_rolls_back(self, label, values):
        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.generate)(
                ProjectGenerateSchema(**{**self.payload, **values}, option_account=True)
            )

        self.assertEqual(ctx.exception.code, "integrity_error")
        self.assertEqual(Project.objects.count(), INITIAL_PROJECT_COUNT)
        self.assertEqual(Account.objects.count(), INITIAL_ACCOUNT_COUNT)

    def test_generate_refuses_a_create_schema(self):
        # The options are what `generate` is for: a bare creation says nothing of them.
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                async_to_sync(self.service.generate)(ProjectCreateSchema(**self.payload))

    @parameterized.expand(
        [
            ("no rule", [], USER_GOLLUM_ID, True),
            ("own projects", ["project_manage_own"], USER_FRODON_ID, True),
            # Refused before the account is generated, and rolled back.
            ("own projects, another's", ["project_manage_own"], USER_GOLLUM_ID, False),
            ("all projects", ["project_manage_all"], USER_GOLLUM_ID, True),
        ]
    )
    def test_generate_access_rules(self, label, rules, user_id, generated):
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ProjectService, user=self.user_frodon)
        data = ProjectGenerateSchema(**self.payload, user=user_id, option_account=True)

        if generated:
            async_to_sync(service.generate)(data)
        else:
            with self.assertRaises(PermissionDenied):
                async_to_sync(service.generate)(data)

        self.assertEqual(Project.objects.filter(code="ROHAN").exists(), generated)
        self.assertEqual(Account.objects.filter(code="ROHAN").exists(), generated)

    # ------------------------------------------
    # Budget
    # ------------------------------------------

    def test_generate_with_a_budget(self):
        project = async_to_sync(self.service.generate)(
            ProjectGenerateSchema(**self.payload, user=USER_GOLLUM_ID, option_account=True, option_budget=True)
        )

        account = Account.objects.get(project=project)
        budget = Budget.objects.get(project=project)
        # On the account generated along, in charge of the responsible of the project.
        self.assertEqual(
            (budget.name, str(budget.user_id), budget.account_id, budget.active),
            ("Ride of the Rohirrim", USER_GOLLUM_ID, account.pk, True),
        )
        # Stored totals refreshed: zero, never null.
        self.assertEqual((budget.total_planned_amount, budget.total_practical_amount), (0, 0))

    def test_generate_a_budget_needs_an_account(self):
        with self.assertNumQueries(0):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.generate)(
                    ProjectGenerateSchema(**self.payload, option_account=False, option_budget=True)
                )

        self.assertIn("option_budget", ctx.exception.dict()[0])
        self.assertEqual(Project.objects.count(), INITIAL_PROJECT_COUNT)
        self.assertFalse(Budget.objects.exists())

    def test_generate_a_budget_rolls_back_with_the_account(self):
        # The account refused: no project, no budget.
        with self.assertRaises(ServiceValidationMultiError):
            async_to_sync(self.service.generate)(
                ProjectGenerateSchema(**{**self.payload, "code": "SHIRE"}, option_account=True, option_budget=True)
            )

        self.assertEqual(Project.objects.count(), INITIAL_PROJECT_COUNT)
        self.assertFalse(Budget.objects.exists())

    # ------------------------------------------
    # Document Folder
    # ------------------------------------------

    @parameterized.expand(
        [
            ("alone", {"option_document": True}),
            ("with an account and a budget", {"option_document": True, "option_account": True, "option_budget": True}),
        ]
    )
    def test_generate_with_a_folder(self, label, options):
        project = async_to_sync(self.service.generate)(ProjectGenerateSchema(**self.payload, **options))

        folder = DocumentFolder.objects.get(project=project)
        # At the top, its path its own pk, as a root created by the service has it.
        self.assertEqual(
            (folder.name, folder.parent_id, folder.parent_path),
            ("Ride of the Rohirrim", None, f"{folder.pk}/"),
        )
        self.assertEqual(Account.objects.filter(project=project).exists(), "option_account" in options)

    def test_generate_a_folder_rolls_back_with_the_account(self):
        # The account refused: no project, no folder.
        with self.assertRaises(ServiceValidationMultiError):
            async_to_sync(self.service.generate)(
                ProjectGenerateSchema(**{**self.payload, "code": "SHIRE"}, option_account=True, option_document=True)
            )

        self.assertEqual(Project.objects.count(), INITIAL_PROJECT_COUNT)
        self.assertFalse(DocumentFolder.objects.exists())
