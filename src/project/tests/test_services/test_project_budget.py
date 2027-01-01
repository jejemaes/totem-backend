from uuid import UUID

from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from account.models import Account, Budget
from document.models import DocumentFolder
from core.testing import ServiceTestCaseMixin
from project.schemas import ProjectFilterSchema, ProjectUpdateSchema
from project.services import ProjectService
from user.tests.test_services.common_user import USER_FRODON_ID, USER_SAM_ID

from .common_project import (
    ACCOUNT_RING_ID,
    PROJECT_GONDOR_ID,
    PROJECT_RING_ID,
    ProjectServiceCommonMixin,
)

BUDGET_RING_ID = "01JB0000000000000000000011"
FOLDER_RING_ID = "01JF0000000000000000000011"


class ProjectBudgetServiceTest(ProjectServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ What a project carries to its budget: its name, its responsible and its
    archiving. The Ring has the budget it generated, on its account; generating
    one is tested with `generate`. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Budget.objects.create(
            id=BUDGET_RING_ID, name="Quest of the Ring", user=cls.user_frodon,
            account=Account.objects.get(pk=ACCOUNT_RING_ID), project=cls.project_ring,
        )

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ProjectService, user=self.user_frodon)

    @parameterized.expand(
        [
            ("the name", {"name": "Return of the King"},
             ("Return of the King", UUID(USER_FRODON_ID), True)),
            ("the responsible", {"user": USER_SAM_ID}, ("Quest of the Ring", UUID(USER_SAM_ID), True)),
            ("no responsible", {"user": None}, ("Quest of the Ring", None, True)),
            # Not the budget's: left alone.
            ("the code", {"code": "KING"}, ("Quest of the Ring", UUID(USER_FRODON_ID), True)),
            ("the note", {"note": "<p>Fly</p>"}, ("Quest of the Ring", UUID(USER_FRODON_ID), True)),
        ]
    )
    def test_update(self, label, values, expected):
        count, _queryset = async_to_sync(self.service.update)({"id": PROJECT_RING_ID}, ProjectUpdateSchema(**values))

        self.assertEqual(count, 1)
        budget = Budget.objects.get(pk=BUDGET_RING_ID)
        self.assertEqual((budget.name, budget.user_id, budget.active), expected)

    def test_update_a_project_without_budget(self):
        # Nothing to carry: the budget of the Ring is left alone.
        async_to_sync(self.service.update)({"id": PROJECT_GONDOR_ID}, ProjectUpdateSchema(name="Minas Tirith"))

        self.assertEqual(Budget.objects.get(pk=BUDGET_RING_ID).name, "Quest of the Ring")

    @parameterized.expand([("archive", False), ("restore", True)])
    def test_toggle_archive(self, label, is_active):
        Budget.objects.filter(pk=BUDGET_RING_ID).update(active=not is_active)

        async_to_sync(self.service.toggle_archive)(ProjectFilterSchema(id=[PROJECT_RING_ID]), is_active)

        self.assertEqual(Budget.objects.get(pk=BUDGET_RING_ID).active, is_active)

    def test_update_carries_the_name_to_the_folder(self):
        # With the budget here: the folder is carried the name the same way.
        DocumentFolder.objects.create(
            id=FOLDER_RING_ID, name="Quest of the Ring", parent_path=f"{FOLDER_RING_ID}/", project=self.project_ring
        )

        async_to_sync(self.service.update)({"id": PROJECT_RING_ID}, ProjectUpdateSchema(name="Return of the King"))

        self.assertEqual(DocumentFolder.objects.get(pk=FOLDER_RING_ID).name, "Return of the King")
        self.assertEqual(Budget.objects.get(pk=BUDGET_RING_ID).name, "Return of the King")
