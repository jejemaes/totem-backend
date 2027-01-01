from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from account.models import Account
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from project.models import Project
from project.schemas import ProjectFilterSchema
from project.services import ProjectService

from .common_project import (
    ACCOUNT_MORIA_ID,
    ACCOUNT_RING_ID,
    ACCOUNT_SHIRE_ID,
    PROJECT_GONDOR_ID,
    PROJECT_MORIA_ID,
    PROJECT_RING_ID,
    ProjectServiceCommonMixin,
)


class ProjectToggleArchiveServiceTest(ProjectServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `ProjectService.toggle_archive`: the update of `active`, carried to the
    accounts, under the update access rules. """

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ProjectService, user=self.user_frodon)

    @parameterized.expand(
        [
            ("archive", [PROJECT_RING_ID, PROJECT_GONDOR_ID], False, 2,
             {PROJECT_RING_ID: False, PROJECT_GONDOR_ID: False}, {ACCOUNT_RING_ID: False}),
            ("restore", [PROJECT_MORIA_ID], True, 1, {PROJECT_MORIA_ID: True}, {ACCOUNT_MORIA_ID: True}),
            # Written as it is: nothing changes, nothing fails.
            ("archive an archived one", [PROJECT_MORIA_ID], False, 1, {}, {}),
        ]
    )
    def test_toggle_archive(self, label, pks, is_active, expected_count, projects, accounts):
        count = async_to_sync(self.service.toggle_archive)(ProjectFilterSchema(id=pks), is_active)

        self.assertEqual(count, expected_count)
        self.assertEqual(
            dict(Project.objects.values_list("pk", "active")),
            {PROJECT_RING_ID: True, PROJECT_GONDOR_ID: True, PROJECT_MORIA_ID: False, **projects},
        )
        # SHIRE is no project's: never touched.
        self.assertEqual(
            dict(Account.objects.values_list("pk", "active")),
            {ACCOUNT_RING_ID: True, ACCOUNT_MORIA_ID: False, ACCOUNT_SHIRE_ID: True, **accounts},
        )

    @parameterized.expand(
        [
            ("no filter", ProjectFilterSchema()),
            ("an empty dict", {}),
        ]
    )
    def test_toggle_archive_refuses_an_empty_selection(self, label, filters):
        # Which would be every project.
        with self.assertNumQueries(0):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.toggle_archive)(filters, False)

        self.assertEqual(ctx.exception.code, "invalid_filters")
        self.assertIn("filters", ctx.exception.dict())
        self.assertFalse(Project.objects.filter(pk__in=[PROJECT_RING_ID, PROJECT_GONDOR_ID], active=False).exists())

    @parameterized.expand(
        [
            ("no rule", [], [PROJECT_RING_ID, PROJECT_GONDOR_ID]),
            ("own projects", ["project_manage_own"], [PROJECT_RING_ID]),
            ("all projects", ["project_manage_all"], [PROJECT_RING_ID, PROJECT_GONDOR_ID]),
        ]
    )
    def test_toggle_archive_access_rules(self, label, rules, archived_pks):
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ProjectService, user=self.user_frodon)

        count = async_to_sync(service.toggle_archive)(
            ProjectFilterSchema(id=[PROJECT_RING_ID, PROJECT_GONDOR_ID]), False
        )

        self.assertEqual(count, len(archived_pks))
        self.assertCountEqual(
            Project.objects.filter(pk__in=[PROJECT_RING_ID, PROJECT_GONDOR_ID], active=False).values_list("pk", flat=True),
            archived_pks,
        )
