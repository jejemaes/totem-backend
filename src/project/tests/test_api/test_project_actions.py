from django.test import TestCase
from freezegun import freeze_time
from parameterized import parameterized

from account.models import Account, Budget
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
    ACCOUNT_SHIRE_ID,
    PERMISSION_DENIED,
    PROJECT_ID1,
    PROJECT_ID2,
    PROJECT_ID3,
    PROJECT_SCOPES,
    CommonTestMixin,
)

CONTACT_ELROND_ID = "01JK0000000000000000000001"

# The three projects and three accounts of `CommonTestMixin`.
INITIAL_PROJECT_COUNT = 3
INITIAL_ACCOUNT_COUNT = 3


@freeze_time("2026-10-15 11:12:13")
class ProjectActionsAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ `POST /project/projects/generate/`: a project, and the account its
    `option_account` asks for, in one transaction. No account scope involved.

    `POST /project/projects/toggle-archive/`: the projects a filter selects,
    archived or restored along with their accounts. JSON:
    `{"filters": {...}, "is_active": <bool>}`. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = PROJECT_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url_generate = "/api/v1/project/projects/generate/"
        cls.url_toggle_archive = "/api/v1/project/projects/toggle-archive/"
        cls.payload_generate = {
            "code": "ROHAN",
            "name": "Ride of the Rohirrim",
            "user": USER_ID2,
            "note": "<p>Forth Eorlingas</p>",
            "option_account": True,
        }
        cls.payload_toggle_archive = {"filters": {"id": [PROJECT_ID1, PROJECT_ID2]}, "is_active": False}

    # ------------------------------------------
    # Generate
    # ------------------------------------------

    @parameterized.expand(
        [
            ("complete", {}, 201, None),
            ("no option", {"option_account": None}, 422, "option_account"),
            ("without account", {"option_account": False}, 201, None),
            ("with a budget", {"option_budget": True}, 201, None),
            ("no budget option", {"option_budget": None}, 422, "option_budget"),
            # A budget is on an account: generated along with one only.
            ("a budget without account", {"option_account": False, "option_budget": True}, 422, "option_budget"),
            ("no name", {"name": None}, 422, "name"),
            ("no code", {"code": None}, 422, "code"),
            ("a lower case code", {"code": "rohan"}, 422, "code"),
            ("the code of a project", {"code": "GONDOR"}, 422, "__all__"),
            ("the name of a project", {"name": "Siege of Gondor"}, 422, "__all__"),
            # Taken by an account of no project: the account refuses it, and the
            # project is rolled back with it.
            ("the code of an account", {"code": "SHIRE"}, 422, "__all__"),
            ("the name of an account", {"name": "Bag End"}, 422, "__all__"),
            # Not taken without an account to generate.
            ("the code of an account, no account", {"code": "SHIRE", "option_account": False}, 201, None),
            ("a malformed user", {"user": "frodon"}, 422, "user"),
            ("an unknown contact", {"contact": "01JK0000000000000000000099"}, 422, "contact"),
            ("no user", {"user": None}, 201, None),
            ("a script in the note", {"note": "<script>alert('Sauron')</script>"}, 422, "note"),
            # Neither what the server owns -- the activity, the status and the
            # dates it stamps -- nor an option not implemented yet.
            ("active", {"active": False}, 422, "active"),
            ("status", {"status": "running"}, 422, "status"),
            ("date_start", {"date_start": "2026-11-01T00:00:00Z"}, 422, "date_start"),
            ("date_end", {"date_end": "2026-12-01T00:00:00Z"}, 422, "date_end"),
            ("option_task", {"option_task": True}, 422, "option_task"),
            ("with a folder", {"option_document": True}, 201, None),
            ("no document option", {"option_document": None}, 422, "option_document"),
            # A folder needs no account.
            ("a folder without account", {"option_account": False, "option_document": True}, 201, None),
        ]
    )
    def test_generate_request(self, label, extra_body, status_code, error_field):
        response = self.do_request("POST", self.url_generate, data={**self.payload_generate, **extra_body})

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])
            self.assertEqual(Project.objects.count(), INITIAL_PROJECT_COUNT)
            self.assertEqual(Account.objects.count(), INITIAL_ACCOUNT_COUNT)

    def test_generate_response(self):
        response = self.do_request("POST", self.url_generate, data=self.payload_generate)
        data = response.json()

        self.assertEqual(response.status_code, 201)
        project = Project.objects.get(pk=data["id"])
        account = Account.objects.get(project=project)
        self.assertEqual(
            (project.code, project.name, str(project.user_id), project.active),
            ("ROHAN", "Ride of the Rohirrim", USER_ID2, True),
        )
        self.assertEqual((account.code, account.name, account.active), ("ROHAN", "Ride of the Rohirrim", True))
        self.assertEqual(
            {name: data[name] for name in ("code", "name", "status", "date_start", "date_end", "note", "active")},
            {
                "code": "ROHAN",
                "name": "Ride of the Rohirrim",
                # Created, so not stamped yet.
                "status": "created",
                "date_start": None,
                "date_end": None,
                "note": "<p>Forth Eorlingas</p>",
                "active": True,
            },
        )
        self.assertEqual(data["user"], {"id": USER_ID2, "login": "gollum@precious.com"})
        self.assertEqual(data["account"], {"id": account.pk, "code": "ROHAN", "name": "Ride of the Rohirrim"})

    def test_generate_response_with_a_budget(self):
        response = self.do_request("POST", self.url_generate, data={**self.payload_generate, "option_budget": True})
        data = response.json()

        self.assertEqual(response.status_code, 201)
        budget = Budget.objects.get(project_id=data["id"])
        self.assertEqual(data["budget"], {"id": budget.pk, "name": "Ride of the Rohirrim"})
        # On the account generated along, in charge of the responsible of the project.
        self.assertEqual(
            (budget.account_id, str(budget.user_id), budget.active), (data["account"]["id"], USER_ID2, True)
        )

    @parameterized.expand(
        [
            # Generating the budget needs no budget scope either.
            (["totem.project.create"], 201),
            (["totem.budget.create"], 403),
        ]
    )
    def test_generate_with_a_budget_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", self.url_generate, data={**self.payload_generate, "option_budget": True})

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(Budget.objects.filter(name="Ride of the Rohirrim").exists(), status_code == 201)

    def test_generate_response_with_a_folder(self):
        response = self.do_request(
            "POST", self.url_generate, data={**self.payload_generate, "option_document": True}
        )
        data = response.json()

        self.assertEqual(response.status_code, 201)
        folder = DocumentFolder.objects.get(project_id=data["id"])
        self.assertEqual(data["document_folder"], {"id": folder.pk, "name": "Ride of the Rohirrim"})
        # At the top.
        self.assertEqual((folder.parent_id, folder.parent_path), (None, f"{folder.pk}/"))

    @parameterized.expand(
        [
            # Generating the folder needs no folder scope either.
            (["totem.project.create"], 201),
            (["totem.documentfolder.create"], 403),
        ]
    )
    def test_generate_with_a_folder_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request(
            "POST", self.url_generate, data={**self.payload_generate, "option_document": True}
        )

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(DocumentFolder.objects.filter(name="Ride of the Rohirrim").exists(), status_code == 201)

    def test_generate_response_without_account(self):
        response = self.do_request("POST", self.url_generate, data={**self.payload_generate, "option_account": False})

        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()["account"])
        self.assertIsNone(response.json()["budget"])
        self.assertIsNone(response.json()["document_folder"])
        self.assertEqual(Account.objects.count(), INITIAL_ACCOUNT_COUNT)

    def test_generate_defaults(self):
        # The user is the acting one, and no account unless asked.
        payload = {"code": "ROHAN", "name": "Ride of the Rohirrim"}

        response = self.do_request("POST", self.url_generate, data=payload)
        data = response.json()

        self.assertEqual(response.status_code, 201)
        self.assertEqual(data["user"]["id"], USER_ID1)
        self.assertIsNone(data["account"])
        self.assertEqual((data["date_start"], data["date_end"], data["note"]), (None, None, None))
        # Nothing generated, nothing to total: null, not zero.
        self.assertEqual((data["contact"], data["total_planned_amount"], data["total_practical_amount"]), (None, None, None))

    def test_generate_response_with_a_contact_and_totals(self):
        Contact.objects.create(id=CONTACT_ELROND_ID, first_name="Elrond", last_name="Half-elven")

        response = self.do_request(
            "POST", self.url_generate, data={**self.payload_generate, "contact": CONTACT_ELROND_ID, "option_budget": True}
        )
        data = response.json()

        self.assertEqual(response.status_code, 201)
        self.assertEqual(data["contact"], {"id": CONTACT_ELROND_ID, "display_name": "Elrond Half-elven", "is_company": False})
        # A fresh account and budget: zero, not null.
        self.assertEqual((data["total_planned_amount"], data["total_practical_amount"]), ("0.00", "0.00"))

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.create"], 201),
            (["totem.project.read", "totem.project.update"], 403),
            # The account is generated with no account scope; and one is no way in.
            (["totem.account.create"], 403),
        ]
    )
    def test_generate_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", self.url_generate, data=self.payload_generate)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)
        self.assertEqual(Account.objects.filter(code="ROHAN").exists(), status_code == 201)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.create"], 201),
            (["totem.project.read", "totem.project.update"], 403),
            (["totem.account.create"], 403),
        ]
    )
    def test_generate_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("POST", self.url_generate, auth="apikey", data=self.payload_generate)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], USER_ID2, 201),
            (["project_manage_own"], USER_ID1, 201),
            # A project generated out of reach is refused, account included.
            (["project_manage_own"], USER_ID2, 403),
            (["project_manage_all"], USER_ID2, 201),
            (["project_manage_own", "project_manage_all"], USER_ID2, 403),
        ]
    )
    def test_generate_user_access_rules(self, rules, user_id, status_code):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("POST", self.url_generate, data={**self.payload_generate, "user": user_id})

        self.assertEqual(response.status_code, status_code)
        created = Project.objects.filter(code="ROHAN")
        if status_code == 201:
            self.assertEqual(
                [(pk, str(user)) for pk, user in created.values_list("pk", "user_id")],
                [(response.json()["id"], user_id)],
            )
        else:
            self.assertFalse(created.exists())
        self.assertEqual(Account.objects.filter(code="ROHAN").exists(), status_code == 201)

    @parameterized.expand(
        [
            ([],),
            (["project_manage_own"],),
            (["project_manage_all"],),
        ]
    )
    def test_generate_apikey_access_rules(self, rules):
        # The rules of the roles do not bound a key. See `ApiKeyAuth`.
        self.role.rules = rules
        self.role.save()

        response = self.do_request("POST", self.url_generate, auth="apikey", data=self.payload_generate)

        self.assertEqual(response.status_code, 201)
        self.assertTrue(Project.objects.filter(pk=response.json()["id"], user_id=USER_ID2).exists())

    # ------------------------------------------
    # Toggle Archive
    # ------------------------------------------

    @parameterized.expand(
        [
            ("ids, as a list", {"id": [PROJECT_ID1, PROJECT_ID2]}, False, 204, None, {PROJECT_ID1: False, PROJECT_ID2: False}),
            ("ids, as a string", {"id": f"{PROJECT_ID1},{PROJECT_ID2}"}, False, 204, None,
             {PROJECT_ID1: False, PROJECT_ID2: False}),
            ("by code", {"code": "RING"}, False, 204, None, {PROJECT_ID1: False}),
            ("restore", {"id": PROJECT_ID3}, True, 204, None, {PROJECT_ID3: True}),
            ("matching nothing", {"id": "01JR0000000000000000000099"}, False, 204, None, {}),
            # Located where ninja puts its own errors on this body.
            ("no filter", {}, False, 422, ["body", "payload", "filters"], {}),
            ("a malformed id", {"id": ["mithril"]}, False, 422, ["body", "payload", "filters", "id", 0], {}),
            ("a malformed activity", {"id": PROJECT_ID1}, "mithril", 422, ["body", "payload", "is_active"], {}),
        ]
    )
    def test_toggle_archive_request(self, label, filters, is_active, status_code, error_loc, written):
        response = self.do_request(
            "POST", self.url_toggle_archive, data={"filters": filters, "is_active": is_active}
        )

        self.assertEqual(response.status_code, status_code)
        if error_loc:
            self.assertEqual([detail["loc"] for detail in response.json()["detail"]], [error_loc])
        self.assertEqual(
            dict(Project.objects.values_list("pk", "active")),
            {PROJECT_ID1: True, PROJECT_ID2: True, PROJECT_ID3: False, **written},
        )

    def test_toggle_archive_request_missing_key(self):
        # Archiving or restoring is said, never assumed from a missing key.
        response = self.do_request("POST", self.url_toggle_archive, data={"filters": {"id": PROJECT_ID1}})

        self.assertEqual(response.status_code, 422)
        self.assertEqual([detail["loc"] for detail in response.json()["detail"]], [["body", "payload", "is_active"]])
        self.assertTrue(Project.objects.get(pk=PROJECT_ID1).active)

    def test_toggle_archive_response(self):
        response = self.do_request("POST", self.url_toggle_archive, data=self.payload_toggle_archive)

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(
            dict(Project.objects.values_list("pk", "active")),
            {PROJECT_ID1: False, PROJECT_ID2: False, PROJECT_ID3: False},
        )
        # Carried to the account of the Ring; Gondor has none; SHIRE is no project's.
        self.assertEqual(
            dict(Account.objects.values_list("pk", "active")),
            {ACCOUNT_RING_ID: False, ACCOUNT_MORIA_ID: False, ACCOUNT_SHIRE_ID: True},
        )

    def test_toggle_archive_response_restore(self):
        response = self.do_request(
            "POST", self.url_toggle_archive, data={"filters": {"id": PROJECT_ID3}, "is_active": True}
        )

        self.assertEqual(response.status_code, 204)
        self.assertTrue(Project.objects.get(pk=PROJECT_ID3).active)
        self.assertTrue(Account.objects.get(pk=ACCOUNT_MORIA_ID).active)

    @parameterized.expand(
        [
            ([], 403),
            # Archiving a project is updating it.
            (["totem.project.update"], 204),
            (["totem.project.create", "totem.project.read"], 403),
            (["totem.account.update"], 403),
        ]
    )
    def test_toggle_archive_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", self.url_toggle_archive, data=self.payload_toggle_archive)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)
        self.assertEqual(Project.objects.get(pk=PROJECT_ID1).active, status_code != 204)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.project.update"], 204),
            (["totem.project.create", "totem.project.read"], 403),
            (["totem.account.update"], 403),
        ]
    )
    def test_toggle_archive_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request(
            "POST", self.url_toggle_archive, auth="apikey", data=self.payload_toggle_archive
        )

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], [PROJECT_ID1, PROJECT_ID2]),
            # Out of reach is left alone, not refused: as any update.
            (["project_manage_own"], [PROJECT_ID1]),
            (["project_manage_all"], [PROJECT_ID1, PROJECT_ID2]),
            (["project_manage_own", "project_manage_all"], [PROJECT_ID1]),
        ]
    )
    def test_toggle_archive_user_access_rules(self, rules, archived_pks):
        self.role.rules = rules
        self.role.save()

        response = self.do_request("POST", self.url_toggle_archive, data=self.payload_toggle_archive)

        self.assertEqual(response.status_code, 204)
        self.assertEqual(
            set(Project.objects.filter(pk__in=[PROJECT_ID1, PROJECT_ID2], active=False).values_list("pk", flat=True)),
            set(archived_pks),
        )

    @parameterized.expand(
        [
            ([],),
            (["project_manage_own"],),
            (["project_manage_all"],),
        ]
    )
    def test_toggle_archive_apikey_access_rules(self, rules):
        self.role.rules = rules
        self.role.save()

        response = self.do_request(
            "POST", self.url_toggle_archive, auth="apikey", data=self.payload_toggle_archive
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Project.objects.filter(pk__in=[PROJECT_ID1, PROJECT_ID2], active=True).exists())

    # ------------------------------------------
    # Utils
    # ------------------------------------------

    def do_request(self, method, url, auth="user", data=None, params=None):
        if auth == "apikey":
            return self.do_api_key_request(url, method, self.api_key_secret, data=data, params=params or {})
        token = mint_access_token(self.user_frodon, get_user_scopes(self.user_frodon))
        return self.do_api_request(url, method, token, data=data, params=params or {})
