from datetime import date
from uuid import UUID

from asgiref.sync import async_to_sync
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from parameterized import parameterized

from account.models import Account
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from project.models import Project
from project.schemas import ProjectCreateSchema, ProjectUpdateSchema
from project.services import ProjectService
from user.tests.test_services.common_user import USER_FRODON_ID, USER_GOLLUM_ID, USER_SAM_ID

from .common_project import (
    ACCOUNT_MORIA_ID,
    ACCOUNT_RING_ID,
    ACCOUNT_SHIRE_ID,
    PROJECT_GONDOR_ID,
    PROJECT_MORIA_ID,
    PROJECT_RING_ID,
    PROJECT_UNKNOWN_ID,
    ProjectServiceCommonMixin,
)

ALL_PROJECT_IDS = [PROJECT_RING_ID, PROJECT_GONDOR_ID, PROJECT_MORIA_ID]

OWN = ["project_manage_own"]
ALL = ["project_manage_all"]


class ProjectServiceTest(ProjectServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `ProjectService`: create, read, update -- carried to the accounts -- and
    default values. `generate` and `toggle_archive` have their own files. """

    payload_create = {"code": "ROHAN", "name": "Ride of the Rohirrim"}

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ProjectService, user=self.user_frodon)

    # ------------------------------------------
    # Composition
    # ------------------------------------------

    @parameterized.expand([("delete",), ("resequence",), ("group_by",)])
    def test_operation_is_not_composed(self, name):
        # Archived, never deleted: see `toggle_archive`.
        self.assertFalse(hasattr(ProjectService, name))

    # ------------------------------------------
    # Create
    # ------------------------------------------

    @parameterized.expand(
        [
            # The roles, the user resolved, then the savepoint, the insert, the
            # access rules checked on the rows, the release.
            ("the user left out: the acting user", {}, 6, {"user_id": UUID(USER_FRODON_ID), "active": True}),
            ("the user given", {"user": USER_SAM_ID}, 6, {"user_id": UUID(USER_SAM_ID)}),
            # Given, even as null, a field is never overwritten by its default.
            ("the user explicitly null", {"user": None}, 5, {"user_id": None}),
            ("the dates", {"date_start": "2026-11-01", "date_end": "2026-11-01"}, 6,
             {"date_start": date(2026, 11, 1), "date_end": date(2026, 11, 1)}),
        ]
    )
    def test_create(self, label, values, query_count, expected_values):
        with self.assertNumQueries(query_count):
            instances = async_to_sync(self.service.create)([ProjectCreateSchema(**{**self.payload_create, **values})])

        self.assertEqual([project.code for project in instances], ["ROHAN"])
        project = Project.objects.get(pk=instances[0].pk)
        self.assertEqual({name: getattr(project, name) for name in expected_values}, expected_values)
        # A bare project: `create` generates nothing, whatever the options.
        self.assertFalse(Account.objects.filter(project=project).exists())

    @parameterized.expand(
        [
            # A lower case code is refused by the schema: see `test_schemas`.
            ("the end before the start", {"date_start": "2026-11-02", "date_end": "2026-11-01"}, 0, "date_end"),
            # The constraints, reported unkeyed.
            ("the code of a project", {"code": "RING"}, "__all__", "__all__"),
            ("the name of a project", {"name": "Siege of Gondor"}, "__all__", "__all__"),
        ]
    )
    def test_create_invalid(self, label, values, error_key, field):
        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.create)([ProjectCreateSchema(**{**self.payload_create, **values})])

        self.assertIn(field, ctx.exception.dict()[error_key])
        self.assertEqual(Project.objects.count(), len(ALL_PROJECT_IDS))

    def test_create_refuses_a_dict(self):
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                async_to_sync(self.service.create)([self.payload_create])

    @parameterized.expand(
        [
            ("no rule", [], USER_GOLLUM_ID, True),
            ("own projects", OWN, USER_FRODON_ID, True),
            ("own projects, another's", OWN, USER_GOLLUM_ID, False),
            ("all projects", ALL, USER_GOLLUM_ID, True),
        ]
    )
    def test_create_access_rules(self, label, rules, user_id, created):
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ProjectService, user=self.user_frodon)

        create = async_to_sync(service.create)
        if created:
            create([ProjectCreateSchema(**self.payload_create, user=user_id)])
        else:
            with self.assertRaises(PermissionDenied):
                create([ProjectCreateSchema(**self.payload_create, user=user_id)])
        self.assertEqual(Project.objects.filter(code="ROHAN").exists(), created)

    # ------------------------------------------
    # Default Values
    # ------------------------------------------

    @parameterized.expand(
        [
            ("acting user", True, {"user": USER_FRODON_ID, "date_start": None, "date_end": None, "note": None}),
            # An API key acts as nobody: the project is in charge of nobody.
            ("no acting user", False, {"user": "None", "date_start": None, "date_end": None, "note": None}),
        ]
    )
    def test_default_values(self, label, with_user, expected):
        service = self.get_service(ProjectService, user=self.user_frodon if with_user else None)

        values = async_to_sync(service._default_values)()

        self.assertEqual({name: str(value) if name == "user" else value for name, value in values.items()}, expected)

    # ------------------------------------------
    # Read
    # ------------------------------------------

    @parameterized.expand(
        [
            ("no rule", [], ALL_PROJECT_IDS),
            ("own projects", OWN, [PROJECT_RING_ID]),
            ("all projects", ALL, ALL_PROJECT_IDS),
            ("both, combined with AND", OWN + ALL, [PROJECT_RING_ID]),
        ]
    )
    def test_read_access_rules(self, label, rules, expected_pks):
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ProjectService, user=self.user_frodon)

        queryset = async_to_sync(service.read)()

        self.assertCountEqual([project.pk for project in queryset], expected_pks)

    def test_read_access_rules_anonymous(self):
        # No role, no rule: every project.
        queryset = async_to_sync(self.get_service(ProjectService).read)()

        self.assertCountEqual([project.pk for project in queryset], ALL_PROJECT_IDS)

    # ------------------------------------------
    # Update
    # ------------------------------------------

    @parameterized.expand(
        [
            # Carried to the account, in the same transaction.
            ("the name", PROJECT_RING_ID, {"name": "Return of the King"},
             {ACCOUNT_RING_ID: ("RING", "Return of the King", True)}),
            ("the code", PROJECT_RING_ID, {"code": "KING"}, {ACCOUNT_RING_ID: ("KING", "Quest of the Ring", True)}),
            # Archived: renamed all the same, still inactive.
            ("an archived project", PROJECT_MORIA_ID, {"name": "Khazad-dum"},
             {ACCOUNT_MORIA_ID: ("MORIA", "Khazad-dum", False)}),
            # No account to carry it to.
            ("a project without account", PROJECT_GONDOR_ID, {"name": "Minas Tirith"}, {}),
            # Nothing the account takes: left alone.
            ("the note", PROJECT_RING_ID, {"note": "<p>Fly</p>"}, {}),
        ]
    )
    def test_update(self, label, pk, values, written):
        count, queryset = async_to_sync(self.service.update)({"id": pk}, ProjectUpdateSchema(**values))

        self.assertEqual(count, 1)
        project = Project.objects.get(pk=pk)
        self.assertEqual({name: getattr(project, name) for name in values}, values)
        self.assertEqual(
            {pk: tuple(values) for pk, *values in Account.objects.values_list("pk", "code", "name", "active")},
            {
                ACCOUNT_RING_ID: ("RING", "Quest of the Ring", True),
                ACCOUNT_MORIA_ID: ("MORIA", "Moria Expedition", False),
                ACCOUNT_SHIRE_ID: ("SHIRE", "Bag End", True),
                **written,
            },
        )

    @parameterized.expand(
        [
            ("the end before the start", {"date_end": "2026-09-22"}, PROJECT_RING_ID, "date_end"),
            ("the code of a project", {"code": "GONDOR"}, "__all__", "__all__"),
            # Free among the projects, taken among the accounts: refused by the
            # account, and the project rolled back with it.
            ("the code of an account", {"code": "SHIRE"}, "__all__", "__all__"),
            ("the name of an account", {"name": "Bag End"}, "__all__", "__all__"),
        ]
    )
    def test_update_invalid(self, label, values, error_key, field):
        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.update)({"id": PROJECT_RING_ID}, ProjectUpdateSchema(**values))

        self.assertIn(field, ctx.exception.dict()[str(error_key)])
        self.assertEqual(
            Project.objects.filter(pk=PROJECT_RING_ID).values_list("code", "name").get(), ("RING", "Quest of the Ring")
        )
        self.assertEqual(
            Account.objects.filter(pk=ACCOUNT_RING_ID).values_list("code", "name").get(), ("RING", "Quest of the Ring")
        )

    def test_update_partial(self):
        async_to_sync(self.service.update)({"id": PROJECT_RING_ID}, ProjectUpdateSchema(date_start="2026-01-01"))

        project = Project.objects.get(pk=PROJECT_RING_ID)
        self.assertEqual((project.date_start, project.date_end), (date(2026, 1, 1), date(2027, 3, 25)))

    def test_update_refuses_a_dict(self):
        with self.assertRaises(TypeError):
            async_to_sync(self.service.update)({"id": PROJECT_RING_ID}, {"name": "Return of the King"})

    def test_update_not_found(self):
        count, queryset = async_to_sync(self.service.update)(
            {"id": PROJECT_UNKNOWN_ID}, ProjectUpdateSchema(name="Return of the King")
        )

        self.assertEqual((count, list(queryset)), (0, []))

    @parameterized.expand(
        [
            ("no rule", [], True),
            ("own projects", OWN, False),
            ("all projects", ALL, True),
        ]
    )
    def test_update_access_rules(self, label, rules, reached):
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ProjectService, user=self.user_frodon)

        count, _queryset = async_to_sync(service.update)({"id": PROJECT_GONDOR_ID}, ProjectUpdateSchema(note="<p>Fly</p>"))

        # Out of reach is no error: the row is not matched.
        self.assertEqual(count, int(reached))
        self.assertEqual(Project.objects.get(pk=PROJECT_GONDOR_ID).note == "<p>Fly</p>", reached)
