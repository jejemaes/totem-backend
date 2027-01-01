from datetime import datetime, timezone
from decimal import Decimal

from django.db.models import F
from django.test import TestCase
from django.utils.dateparse import parse_datetime
from freezegun import freeze_time
from parameterized import parameterized

from account.models import Account, Budget, Expense
from contact.models import Contact
from document.models import DocumentFolder
from authentication.testing import mint_access_token
from core.testing import APITestCaseMixin
from project.models import Project
from user.access_rights import get_user_scopes
from user.tests.test_api.common import USER_ID1, USER_ID2

from .common import (
    ACCOUNT_MORIA_ID,
    ACCOUNT_RING_ID,
    PERMISSION_DENIED,
    PROJECT_ID1,
    PROJECT_ID2,
    PROJECT_ID3,
    PROJECT_SCOPES,
    CommonTestMixin,
)

PROJECT_ID4 = "01JR0000000000000000000099"  # matches no project

CONTACT_ELROND_ID = "01JK0000000000000000000001"

# The moment frozen for the whole class, which a move of status stamps.
NOW = datetime(2026, 10, 15, 11, 12, 13, tzinfo=timezone.utc)
RING_START = datetime(2026, 9, 23, 8, 0, tzinfo=timezone.utc)
MORIA_START = datetime(2026, 1, 10, 8, 0, tzinfo=timezone.utc)
MORIA_END = datetime(2026, 2, 20, 17, 30, tzinfo=timezone.utc)

ALL_PROJECT_IDS = [PROJECT_ID1, PROJECT_ID2, PROJECT_ID3]

PROJECT_FIELDS = [
    "id",
    "code",
    "name",
    "user",
    "contact",
    "status",
    "date_start",
    "date_end",
    "note",
    "active",
    "total_planned_amount",
    "total_practical_amount",
    "expense_count",
    "account",
    "budget",
    "document_folder",
    "create_date",
    "update_date",
]


@freeze_time("2026-10-15 11:12:13")
class ProjectAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ The list, the retrieve and the update of `/project/projects/`. The
    creation is `generate`, and the archiving `toggle-archive`: see
    `ProjectActionsAPITest`. Quest of the Ring (PROJECT_ID1) is in charge of
    Frodon, who acts; Siege of Gondor (PROJECT_ID2) of Gollum; Moria (PROJECT_ID3)
    of nobody. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = PROJECT_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/project/projects/"
        cls.url_detail = f"/api/v1/project/projects/{PROJECT_ID1}/"
        cls.payload_update = {
            "code": "RING-2",
            "name": "Return of the King",
            "user": USER_ID2,
            "note": "<p>There and back again</p>",
        }

    # ------------------------------------------
    # Surface
    # ------------------------------------------

    @parameterized.expand(
        [
            # Created through `generate` only: the generic creation generates nothing.
            ("create", "POST", "/api/v1/project/projects/", 405),
            ("default values", "GET", "/api/v1/project/projects/default-values/", 404),
            # Archived, never deleted.
            ("delete", "DELETE", f"/api/v1/project/projects/{PROJECT_ID1}/", 405),
        ]
    )
    def test_operation_is_not_routed(self, label, method, url, status_code):
        response = self.do_request(method, url, data={"code": "ROHAN", "name": "Rohan"} if method == "POST" else None)

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(Project.objects.count(), len(ALL_PROJECT_IDS))

    # ------------------------------------------
    # List Operation
    # ------------------------------------------

    def test_list_response(self):
        response = self.do_request("GET", self.url)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(data), {"count", "results", "next", "previous"})
        # The archived one too: filtering them out is the client's choice.
        self.assertEqual({item["id"] for item in data["results"]}, set(ALL_PROJECT_IDS))

        for item in data["results"]:
            self.assert_api_format(item, Project.objects.get(pk=item["id"]))

    @parameterized.expand(
        [
            ({"id": f"{PROJECT_ID1},{PROJECT_ID3}"}, [PROJECT_ID1, PROJECT_ID3]),
            ({"name": "ring"}, [PROJECT_ID1]),
            ({"code": "go"}, [PROJECT_ID2]),
            ({"search": "mori"}, [PROJECT_ID3]),
            ({"user": USER_ID2}, [PROJECT_ID2]),
            ({"user": "null"}, [PROJECT_ID3]),
            ({"active": True}, [PROJECT_ID1, PROJECT_ID2]),
            ({"active": False}, [PROJECT_ID3]),
            ({"has_account": True}, [PROJECT_ID1, PROJECT_ID3]),
            ({"has_account": False}, [PROJECT_ID2]),
            ({"status": "running"}, [PROJECT_ID1]),
            ({"status": "created,finished"}, [PROJECT_ID2, PROJECT_ID3]),
            # Moments, bounds included; a project not yet stamped matches no bound.
            ({"date_start_from": "2026-09-23T08:00:00Z"}, [PROJECT_ID1]),
            ({"date_start_to": "2026-09-23T07:59:59Z"}, [PROJECT_ID3]),
            ({"date_end_from": "2026-02-20T17:30:01Z"}, []),
            ({"date_end_to": "2026-02-20T17:30:00Z"}, [PROJECT_ID3]),
        ]
    )
    def test_list_filters(self, filters, expected_pks):
        response = self.do_request("GET", self.url, params=filters)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in data["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ({"has_budget": True}, [PROJECT_ID1]),
            ({"has_budget": False}, [PROJECT_ID2, PROJECT_ID3]),
        ]
    )
    def test_list_filters_has_budget(self, filters, expected_pks):
        # Given here rather than in the data, where it would move every query count.
        Budget.objects.create(
            name="Quest of the Ring", account=Account.objects.get(pk=ACCOUNT_RING_ID), project=self.project_ring
        )

        response = self.do_request("GET", self.url, params=filters)

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.json()["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ({"contact": CONTACT_ELROND_ID}, [PROJECT_ID1]),
            ({"contact": "null"}, [PROJECT_ID2, PROJECT_ID3]),
        ]
    )
    def test_list_filters_contact(self, filters, expected_pks):
        # Given here rather than in the data, where it would move every query count.
        Project.objects.filter(pk=PROJECT_ID1).update(
            contact=Contact.objects.create(id=CONTACT_ELROND_ID, first_name="Elrond", last_name="Half-elven")
        )

        response = self.do_request("GET", self.url, params=filters)

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.json()["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ({"active": "not a boolean"}, "active"),
            ({"has_account": "not a boolean"}, "has_account"),
            ({"has_budget": "not a boolean"}, "has_budget"),
            ({"user": "frodon"}, "user"),
            ({"id": "not-a-ulid"}, "id"),
            ({"date_start_from": "the third age"}, "date_start_from"),
        ]
    )
    def test_list_invalid_filters(self, filters, error_field):
        response = self.do_request("GET", self.url, params=filters)

        self.assertEqual(response.status_code, 422)
        # The last name in `loc`: a multi-valued filter puts the index of the faulty item after it.
        self.assertEqual(
            [[part for part in detail["loc"] if isinstance(part, str)][-1] for detail in response.json()["detail"]],
            [error_field],
        )

    @parameterized.expand(
        [
            ([], ["code", "id"]),  # default
            (["-name"], ["-name", "id"]),
            (["status"], ["status", "id"]),
            (["date_start"], ["date_start", "id"]),
            (["-date_end"], ["-date_end", "id"]),
            (["active"], ["active", "id"]),
            (["create_date"], ["create_date", "id"]),
        ]
    )
    def test_list_ordering(self, ordering_fields, order_by):
        params = {"ordering": ",".join(ordering_fields)} if ordering_fields else {}

        response = self.do_request("GET", self.url, params=params)

        self.assertEqual(response.status_code, 200)
        # Nulls last, as the service orders them.
        expected = list(
            Project.objects.order_by(
                *[
                    F(name[1:]).desc(nulls_last=True) if name.startswith("-") else F(name).asc(nulls_last=True)
                    for name in order_by
                ]
            ).values_list("pk", flat=True)
        )
        self.assertEqual([item["id"] for item in response.json()["results"]], expected)

    # The query counts include the one minting the token reads the roles with.
    @parameterized.expand(
        [
            # Authenticating is 3, the count 1, the projects 1; then one per
            # relation, the account, the budget and the folder included: their
            # foreign key is loaded with them; and one per total, a virtual field.
            # No project has a contact here: its prefetch has no key to read.
            ([], PROJECT_FIELDS, 12),  # default means all fields
            (["expense_count"], ["id", "expense_count"], 6),
            (["contact"], ["id", "contact"], 5),
            (["total_planned_amount", "total_practical_amount"],
             ["id", "total_planned_amount", "total_practical_amount"], 7),
            (["name"], ["id", "name"], 5),  # `id` is always returned
            (["account"], ["id", "account"], 6),
            (["budget"], ["id", "budget"], 6),
            (["document_folder"], ["id", "document_folder"], 6),
        ]
    )
    def test_list_query_fields(self, query_fields, received_fields, query_count):
        params = {"fields": ",".join(query_fields)} if query_fields else {}

        with self.assertNumQueries(query_count):
            response = self.do_request("GET", self.url, params=params)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["count"], len(ALL_PROJECT_IDS))
        for item in data["results"]:
            self.assert_api_format(item, Project.objects.get(pk=item["id"]), received_fields)

    @parameterized.expand(
        [
            (["not_existing_field"],),
            (["not_existing_field", "user"],),
            (["user_id"],),  # the ORM name of a relation is not a public token
        ]
    )
    def test_list_invalid_query_fields(self, query_fields):
        response = self.do_request("GET", self.url, params={"fields": ",".join(query_fields)})

        self.assertEqual(response.status_code, 422)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.read"], 200),
            (["totem.project.create", "totem.project.update"], 403),
            # The account of a project is no way into the project.
            (["totem.account.read"], 403),
        ]
    )
    def test_list_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.read"], 200),
            (["totem.project.create", "totem.project.update"], 403),
            (["totem.account.read"], 403),
        ]
    )
    def test_list_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url, auth="apikey")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], ALL_PROJECT_IDS),
            (["project_manage_own"], [PROJECT_ID1]),
            (["project_manage_all"], ALL_PROJECT_IDS),
            # The rules of one role combine with AND.
            (["project_manage_own", "project_manage_all"], [PROJECT_ID1]),
        ]
    )
    def test_list_user_access_rules(self, rules, expected_pks):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.json()["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ([],),
            (["project_manage_own"],),
            (["project_manage_all"],),
        ]
    )
    def test_list_apikey_access_rules(self, rules):
        # A key has no user, hence no role: it reads every project. See `ApiKeyAuth`.
        self.role.rules = rules
        self.role.save()

        response = self.do_request("GET", self.url, auth="apikey")

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.json()["results"]}, set(ALL_PROJECT_IDS))

    # ------------------------------------------
    # Retrieve Operation
    # ------------------------------------------

    @parameterized.expand(
        [
            ("two expenses on the account", PROJECT_ID1, 2),
            # An expense of another account is not the project's.
            ("none on the account", PROJECT_ID3, 0),
            # No account: zero, not null.
            ("no account", PROJECT_ID2, 0),
        ]
    )
    def test_retrieve_response_expense_count(self, label, pk, count):
        Expense.objects.bulk_create([
            Expense(name="Lembas", account=self.account_ring, amount_subtotal=Decimal("10.00")),
            Expense(name="Rope", account=self.account_ring, amount_subtotal=Decimal("5.00")),
            Expense(name="Pipe-weed", account=self.account_shire, amount_subtotal=Decimal("3.00")),
        ])

        response = self.do_request("GET", f"{self.url}{pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["expense_count"], count)

    @parameterized.expand(
        [
            # The Ring has an account, and here a budget: both totals read.
            ("an account and a budget", PROJECT_ID1, "-250.00", "120.50"),
            # Gondor has neither: both null, not zero.
            ("neither", PROJECT_ID2, None, None),
            # Moria has an account only.
            ("an account only", PROJECT_ID3, None, "0.00"),
        ]
    )
    def test_retrieve_response_totals(self, label, pk, planned, practical):
        Account.objects.filter(pk=ACCOUNT_RING_ID).update(total_credit=Decimal("200.50"), total_debit=Decimal("-80.00"))
        Budget.objects.create(
            name="Quest of the Ring", account=self.account_ring, project=self.project_ring,
        )
        Budget.objects.filter(project=self.project_ring).update(total_planned_amount=Decimal("-250.00"))

        response = self.do_request("GET", f"{self.url}{pk}/")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual((data["total_planned_amount"], data["total_practical_amount"]), (planned, practical))
        self.assert_api_format(data, Project.objects.get(pk=pk))

    def test_retrieve_response(self):
        response = self.do_request("GET", self.url_detail)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assert_api_format(data, Project.objects.get(pk=PROJECT_ID1))
        self.assertEqual(data["account"], {"id": ACCOUNT_RING_ID, "code": "RING", "name": "Quest of the Ring"})

    def test_retrieve_response_without_relations(self):
        # No user, no account: both null, and still in the response.
        Project.objects.filter(pk=PROJECT_ID2).update(user=None)
        response = self.do_request("GET", f"{self.url}{PROJECT_ID2}/")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(data["user"])
        self.assertIsNone(data["account"])
        self.assert_api_format(data, Project.objects.get(pk=PROJECT_ID2))

    def test_retrieve_response_without_account_scope(self):
        # The account is rendered all the same: the project is its only door here.
        self.role.permissions = ["totem.project.read"]
        self.role.save()

        response = self.do_request("GET", self.url_detail)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["account"]["id"], ACCOUNT_RING_ID)

    def test_retrieve_not_found(self):
        response = self.do_request("GET", f"{self.url}{PROJECT_ID4}/")

        self.assertEqual(response.status_code, 404)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.read"], 200),
            (["totem.project.create", "totem.project.update"], 403),
            (["totem.account.read"], 403),
        ]
    )
    def test_retrieve_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("GET", self.url_detail)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.read"], 200),
            (["totem.project.create", "totem.project.update"], 403),
            (["totem.account.read"], 403),
        ]
    )
    def test_retrieve_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url_detail, auth="apikey")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], PROJECT_ID2, 200),
            (["project_manage_own"], PROJECT_ID1, 200),
            (["project_manage_own"], PROJECT_ID2, 404),  # out of reach reads as unknown
            (["project_manage_all"], PROJECT_ID2, 200),
            (["project_manage_own", "project_manage_all"], PROJECT_ID2, 404),
        ]
    )
    def test_retrieve_user_access_rules(self, rules, pk, status_code):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("GET", f"{self.url}{pk}/")

        self.assertEqual(response.status_code, status_code)
        if status_code == 200:
            self.assertEqual(response.json()["id"], pk)

    @parameterized.expand(
        [
            ([],),
            (["project_manage_own"],),
            (["project_manage_all"],),
        ]
    )
    def test_retrieve_apikey_access_rules(self, rules):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("GET", f"{self.url}{PROJECT_ID2}/", auth="apikey")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], PROJECT_ID2)

    # ------------------------------------------
    # Update Operation
    # ------------------------------------------

    @parameterized.expand(
        [
            ({"name": None}, 422, "name"),
            ({"code": None}, 422, "code"),
            ({"code": "ring"}, 422, "code"),  # upper case only
            ({"code": "GONDOR"}, 422, "__all__"),  # another project's
            ({"name": "Siege of Gondor"}, 422, "__all__"),
            # Taken by an account of no project: the account refuses it.
            ({"code": "SHIRE"}, 422, "__all__"),
            ({"name": "Bag End"}, 422, "__all__"),
            ({"user": None}, 200, None),
            ({"user": "frodon"}, 422, "user"),
            ({"contact": None}, 200, None),
            ({"contact": "01JK0000000000000000000099"}, 422, "contact"),  # unknown
            ({"status": None}, 422, "status"),
            ({"status": "paused"}, 422, "status"),
            ({"note": "<script>alert('Sauron')</script>"}, 422, "note"),
            ({"note": None}, 200, None),
        ]
    )
    def test_update_request_field_validation(self, body, status_code, error_field):
        response = self.do_request("PATCH", self.url_detail, data=body)

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])
            # Nothing written, on the project nor on its account.
            self.assertEqual(
                Project.objects.filter(pk=PROJECT_ID1).values_list("code", "name").get(), ("RING", "Quest of the Ring")
            )
            self.assertEqual(
                Account.objects.filter(pk=ACCOUNT_RING_ID).values_list("code", "name").get(),
                ("RING", "Quest of the Ring"),
            )

    def test_update_response(self):
        response = self.do_request("PATCH", self.url_detail, data=self.payload_update)

        self.assertEqual(response.status_code, 200)
        self.assert_api_format(response.json(), Project.objects.get(pk=PROJECT_ID1))
        # Carried to the account, which the response renders renamed.
        self.assertEqual(
            response.json()["account"], {"id": ACCOUNT_RING_ID, "code": "RING-2", "name": "Return of the King"}
        )
        self.assertEqual(
            Account.objects.filter(pk=ACCOUNT_RING_ID).values_list("code", "name", "active").get(),
            ("RING-2", "Return of the King", True),
        )

    def test_update_the_contact(self):
        Contact.objects.create(id=CONTACT_ELROND_ID, first_name="Elrond", last_name="Half-elven")

        response = self.do_request("PATCH", self.url_detail, data={"contact": CONTACT_ELROND_ID})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["contact"]["id"], CONTACT_ELROND_ID)
        self.assertEqual(Project.objects.get(pk=PROJECT_ID1).contact_id, CONTACT_ELROND_ID)

    def test_update_an_archived_project(self):
        # Still written; its account stays inactive.
        response = self.do_request("PATCH", f"{self.url}{PROJECT_ID3}/", data={"name": "Khazad-dum"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            Account.objects.filter(pk=ACCOUNT_MORIA_ID).values_list("name", "active").get(), ("Khazad-dum", False)
        )

    @parameterized.expand(
        [
            # Forward: the date of the new status stamped, the other one kept.
            ("created to running", PROJECT_ID2, "running", 200, (NOW, None)),
            ("created to finished", PROJECT_ID2, "finished", 200, (None, NOW)),
            ("running to finished", PROJECT_ID1, "finished", 200, (RING_START, NOW)),
            # Back to created: started over, both dates cleared.
            ("finished to created", PROJECT_ID3, "created", 200, (None, None)),
            # Staying is no move: the date is not stamped again.
            ("running to running", PROJECT_ID1, "running", 200, (RING_START, None)),
            ("finished to finished", PROJECT_ID3, "finished", 200, (MORIA_START, MORIA_END)),
            # Backward otherwise: refused, nothing written.
            ("running to created", PROJECT_ID1, "created", 422, (RING_START, None)),
            ("finished to running", PROJECT_ID3, "running", 422, (MORIA_START, MORIA_END)),
        ]
    )
    def test_update_status(self, label, pk, status, status_code, dates):
        status_before = Project.objects.get(pk=pk).status

        response = self.do_request("PATCH", f"{self.url}{pk}/", data={"status": status})

        self.assertEqual(response.status_code, status_code)
        project = Project.objects.get(pk=pk)
        self.assertEqual(project.status, status if status_code == 200 else status_before)
        self.assertEqual((project.date_start, project.date_end), dates)
        if status_code == 200:
            self.assert_api_format(response.json(), project)
        else:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], ["status"])

    def test_update_ignores_the_dates(self):
        # Stamped by the status only.
        response = self.do_request(
            "PATCH", self.url_detail, data={"date_start": "2020-01-01T00:00:00Z", "date_end": "2020-02-01T00:00:00Z"}
        )

        self.assertEqual(response.status_code, 200)
        project = Project.objects.get(pk=PROJECT_ID1)
        self.assertEqual((project.date_start, project.date_end), (RING_START, None))

    def test_update_ignores_the_activity(self):
        # Archived through `toggle-archive` only.
        response = self.do_request("PATCH", self.url_detail, data={"active": False})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Project.objects.get(pk=PROJECT_ID1).active)
        self.assertTrue(Account.objects.get(pk=ACCOUNT_RING_ID).active)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.update"], 200),
            (["totem.project.create", "totem.project.read"], 403),
            # Renaming the account of a project needs no account scope, nor gives one.
            (["totem.account.update"], 403),
        ]
    )
    def test_update_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("PATCH", self.url_detail, data=self.payload_update)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)
            self.assertEqual(Project.objects.get(pk=PROJECT_ID1).name, "Quest of the Ring")

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.update"], 200),
            (["totem.project.create", "totem.project.read"], 403),
            (["totem.account.update"], 403),
        ]
    )
    def test_update_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("PATCH", self.url_detail, auth="apikey", data=self.payload_update)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], PROJECT_ID2, 200),
            (["project_manage_own"], PROJECT_ID1, 200),
            (["project_manage_own"], PROJECT_ID2, 404),
            (["project_manage_all"], PROJECT_ID2, 200),
            (["project_manage_own", "project_manage_all"], PROJECT_ID2, 404),
        ]
    )
    def test_update_user_access_rules(self, rules, pk, status_code):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("PATCH", f"{self.url}{pk}/", data={"note": "<p>Fly, you fools</p>"})

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(
            Project.objects.get(pk=pk).note == "<p>Fly, you fools</p>", status_code == 200
        )

    @parameterized.expand(
        [
            ([],),
            (["project_manage_own"],),
            (["project_manage_all"],),
        ]
    )
    def test_update_apikey_access_rules(self, rules):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("PATCH", f"{self.url}{PROJECT_ID2}/", auth="apikey", data={"note": "<p>Fly</p>"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Project.objects.get(pk=PROJECT_ID2).note, "<p>Fly</p>")

    # ------------------------------------------
    # Utils
    # ------------------------------------------

    def do_request(self, method, url, auth="user", data=None, params=None):
        if auth == "apikey":
            return self.do_api_key_request(url, method, self.api_key_secret, data=data, params=params or {})
        token = mint_access_token(self.user_frodon, get_user_scopes(self.user_frodon))
        return self.do_api_request(url, method, token, data=data, params=params or {})

    def assert_api_format(self, api_data, obj, fields=None):
        fields = fields or PROJECT_FIELDS

        if "id" in fields:
            self.assertEqual(api_data["id"], str(obj.id))
        for name in ("code", "name", "note", "active"):
            if name in fields:
                self.assertEqual(api_data[name], getattr(obj, name))
        if "status" in fields:
            self.assertEqual(api_data["status"], obj.status)
        for name in ("date_start", "date_end"):
            if name in fields:
                value = getattr(obj, name)
                self.assertEqual(parse_datetime(api_data[name]) if api_data[name] else None, value)
        if "user" in fields:
            self.assertEqual(
                api_data["user"], {"id": str(obj.user.pk), "login": obj.user.username} if obj.user else None
            )
        if "contact" in fields:
            self.assertEqual(
                api_data["contact"],
                {"id": obj.contact.pk, "display_name": obj.contact.display_name, "is_company": obj.contact.is_company}
                if obj.contact else None,
            )
        if "expense_count" in fields:
            self.assertEqual(
                api_data["expense_count"], Project.objects.with_computed("expense_count").get(pk=obj.pk).expense_count
            )
        totals = [name for name in ("total_planned_amount", "total_practical_amount") if name in fields]
        if totals:
            computed = Project.objects.with_computed(*totals).get(pk=obj.pk)
            for name in totals:
                # Amounts travel as strings, exact to the cent; null without what they read.
                value = getattr(computed, name)
                self.assertEqual(Decimal(api_data[name]) if api_data[name] is not None else None, value)
        if "account" in fields:
            account = Account.objects.filter(project=obj).first()
            self.assertEqual(
                api_data["account"],
                {"id": account.pk, "code": account.code, "name": account.name} if account else None,
            )
        if "budget" in fields:
            budget = Budget.objects.filter(project=obj).first()
            self.assertEqual(api_data["budget"], {"id": budget.pk, "name": budget.name} if budget else None)
        if "document_folder" in fields:
            folder = DocumentFolder.objects.filter(project=obj).first()
            self.assertEqual(api_data["document_folder"], {"id": folder.pk, "name": folder.name} if folder else None)
        for name in ("create_date", "update_date"):
            if name in fields:
                self.assertEqual(parse_datetime(api_data[name]), getattr(obj, name))

        self.assertEqual(set(fields), set(api_data))
