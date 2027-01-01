from datetime import datetime

from django.test import TestCase
from freezegun import freeze_time
from parameterized import parameterized

from authentication.testing import mint_access_token
from core.testing import APITestCaseMixin
from document.models import Document, DocumentFolder
from project.models import Project
from user.access_rights import get_user_scopes

from .common import (
    DOCUMENT_NOTES_ID,
    FOLDER_ARCHIVES_ID,
    FOLDER_COUNCIL_ID,
    FOLDER_INBOX_ID,
    FOLDER_RINGS_ID,
    FOLDER_SCOPES,
    PERMISSION_DENIED,
    CommonTestMixin,
)

FOLDER_ID5 = "01JF0000000000000000000099"  # matches no folder

ALL_FOLDER_IDS = [FOLDER_ARCHIVES_ID, FOLDER_COUNCIL_ID, FOLDER_RINGS_ID, FOLDER_INBOX_ID]

FOLDER_FIELDS = ["id", "name", "parent", "parent_path", "project", "create_date", "update_date"]

# The fields of the creation having a default: the nullable `parent`; `name` has none.
FOLDER_DEFAULT_FIELDS = ["parent"]


# Frozen: the API renders a date to the millisecond, the database keeps microseconds.
@freeze_time("2026-10-15 11:12:13")
class DocumentFolderAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ No `*_access_rules` tests: no `BaseRule` is registered for
    `DocumentFolder`, so whoever holds a scope reaches every folder.

    `/tree/` has its own file, `test_document_folder_actions`. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = FOLDER_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/document/folders/"
        cls.url_detail = f"/api/v1/document/folders/{FOLDER_RINGS_ID}/"
        cls.url_default_values = "/api/v1/document/folders/default-values/"
        cls.payload_create = {"name": "Treaties", "parent": FOLDER_ARCHIVES_ID}
        cls.payload_update = {"name": "Rings of Power"}

    # ------------------------------------------
    # List Operation
    # ------------------------------------------

    def test_list_response(self):
        response = self.do_request("GET", self.url)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(data), {"count", "results", "next", "previous"})
        self.assertEqual(data["count"], len(ALL_FOLDER_IDS))
        self.assertEqual({item["id"] for item in data["results"]}, set(ALL_FOLDER_IDS))

        for item in data["results"]:
            self.assert_api_format(item, DocumentFolder.objects.get(id=item["id"]))

    @parameterized.expand(
        [
            ({"id": f"{FOLDER_COUNCIL_ID},{FOLDER_INBOX_ID}"}, [FOLDER_COUNCIL_ID, FOLDER_INBOX_ID]),
            ({"parent": FOLDER_ARCHIVES_ID}, [FOLDER_COUNCIL_ID]),
            ({"parent": "null"}, [FOLDER_ARCHIVES_ID, FOLDER_INBOX_ID]),
            ({"parent": f"{FOLDER_COUNCIL_ID},null"}, [FOLDER_ARCHIVES_ID, FOLDER_RINGS_ID, FOLDER_INBOX_ID]),
            # The folder and every folder below it.
            ({"root": FOLDER_ARCHIVES_ID}, [FOLDER_ARCHIVES_ID, FOLDER_COUNCIL_ID, FOLDER_RINGS_ID]),
            ({"root": FOLDER_COUNCIL_ID}, [FOLDER_COUNCIL_ID, FOLDER_RINGS_ID]),
            ({"root": FOLDER_ID5}, []),
        ]
    )
    def test_list_filters(self, filters, expected_pks):
        response = self.do_request("GET", self.url, params=filters)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in data["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ({"id": "not-a-ulid"}, "id"),
            # A folder is never null.
            ({"id": "null"}, "id"),
            ({"parent": "not-a-ulid"}, "parent"),
            ({"root": "not-a-ulid"}, "root"),
        ]
    )
    def test_list_invalid_filters(self, filters, error_field):
        response = self.do_request("GET", self.url, params=filters)

        self.assertEqual(response.status_code, 422)
        # The last name in `loc`: a multi-valued filter puts the index of the faulty item after it.
        self.assertEqual([[part for part in detail["loc"] if isinstance(part, str)][-1] for detail in response.json()["detail"]], [error_field])

    @parameterized.expand(
        [
            ([], ["name", "id"]),  # default
            (["name"], ["name", "id"]),
            (["-name"], ["-name", "id"]),
            (["-create_date"], ["-create_date", "id"]),
        ]
    )
    def test_list_ordering(self, ordering_fields, order_by):
        params = {"ordering": ",".join(ordering_fields)} if ordering_fields else {}

        response = self.do_request("GET", self.url, params=params)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [str(pk) for pk in DocumentFolder.objects.order_by(*order_by).values_list("pk", flat=True)],
        )

    def test_list_ordering_by_path_is_refused(self):
        # Readable, but not an ordering field: see `DocumentFolderController`.
        response = self.do_request("GET", self.url, params={"ordering": "parent_path"})

        self.assertEqual(response.status_code, 422)

    # The query counts include the one minting the token reads the roles with.
    @parameterized.expand(
        [
            ([], FOLDER_FIELDS, 6),  # default means all fields
            (["name"], ["id", "name"], 5),  # `id` is always returned
            (["parent"], ["id", "parent"], 6),  # the relation costs its prefetch
            (["parent_path"], ["id", "parent_path"], 5),
        ]
    )
    def test_list_query_fields(self, query_fields, received_fields, query_count):
        params = {"fields": ",".join(query_fields)} if query_fields else {}

        with self.assertNumQueries(query_count):
            response = self.do_request("GET", self.url, params=params)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["count"], len(ALL_FOLDER_IDS))
        for item in data["results"]:
            self.assert_api_format(item, DocumentFolder.objects.get(pk=item["id"]), received_fields)

    @parameterized.expand(
        [
            (["not_existing_field"],),
            (["not_existing_field", "parent"],),
            (["children"],),  # a reverse relation the schema does not publish
            (["documents"],),
        ]
    )
    def test_list_invalid_query_fields(self, query_fields):
        response = self.do_request("GET", self.url, params={"fields": ",".join(query_fields)})

        self.assertEqual(response.status_code, 422)

    @parameterized.expand(
        [
            ("COUNCIL", [FOLDER_COUNCIL_ID]),  # case insensitive
            ("in", [FOLDER_RINGS_ID, FOLDER_INBOX_ID]),
            ("mordor", []),
        ]
    )
    def test_list_searching(self, search_term, expected_pks):
        response = self.do_request("GET", self.url, params={"search": search_term})
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["count"], len(expected_pks))
        self.assertEqual({item["id"] for item in data["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.read"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.read"], 403),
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
            (["totem.documentfolder.read"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.read"], 403),
        ]
    )
    def test_list_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url, auth="apikey")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Retrieve Operation
    # ------------------------------------------

    def test_retrieve_response(self):
        response = self.do_request("GET", self.url_detail)

        self.assertEqual(response.status_code, 200)
        self.assert_api_format(response.json(), self.folder_rings)

    def test_retrieve_response_without_parent(self):
        # A folder at the top: the key still present, null.
        response = self.do_request("GET", f"{self.url}{FOLDER_INBOX_ID}/")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assert_api_format(data, self.folder_inbox)
        self.assertIsNone(data["parent"])

    def test_retrieve_not_found(self):
        response = self.do_request("GET", f"{self.url}{FOLDER_ID5}/")

        self.assertEqual(response.status_code, 404)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.read"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.read"], 403),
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
            (["totem.documentfolder.read"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.read"], 403),
        ]
    )
    def test_retrieve_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url_detail, auth="apikey")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Create Operation
    # ------------------------------------------

    @parameterized.expand(
        [
            ({"name": None}, 422, "name"),
            ({"parent": FOLDER_ID5}, 422, "parent"),
            ({"parent": "not-a-ulid"}, 422, "parent"),
            # A folder at the top.
            ({"parent": None}, 201, None),
            # No unique name: a second Council, elsewhere or not.
            ({"name": "Council"}, 201, None),
            ({"name": "Council", "parent": FOLDER_ARCHIVES_ID}, 201, None),
            # Not writable: derived from the parent, whatever is sent.
            ({"parent_path": "forged/"}, 201, None),
        ]
    )
    def test_create_request_field_validation(self, extra_body, status_code, error_field):
        response = self.do_request("POST", self.url, data={**self.payload_create, **extra_body})

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])
        else:
            data = response.json()
            parent = data["parent"]["id"] if data["parent"] else None
            self.assertEqual(data["parent_path"], f"{parent}/{data['id']}/" if parent else f"{data['id']}/")

    def test_create_response(self):
        response = self.do_request("POST", self.url, data=self.payload_create)
        data = response.json()

        self.assertEqual(response.status_code, 201)
        self.assert_api_format(data, DocumentFolder.objects.get(id=data["id"]))
        self.assertEqual(data["parent_path"], f"{FOLDER_ARCHIVES_ID}/{data['id']}/")

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.create"], 201),
            (["totem.documentfolder.read", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.create"], 403),
        ]
    )
    def test_create_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", self.url, data=self.payload_create)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.create"], 201),
            (["totem.documentfolder.read", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.create"], 403),
        ]
    )
    def test_create_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("POST", self.url, auth="apikey", data=self.payload_create)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Default Values Operation
    # ------------------------------------------

    @parameterized.expand(
        [
            ({}, 200, None),
            ({"fields": "name,parent"}, 200, None),
            ({"fields": "parent_path"}, 422, "fields"),  # derived, never given
        ]
    )
    def test_default_value_request(self, params, status_code, error_field):
        response = self.do_request("GET", self.url_default_values, params=params)

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])

    @parameterized.expand([("user",), ("apikey",)])
    def test_default_value_response(self, auth):
        response = self.do_request("GET", self.url_default_values, auth=auth)

        self.assertEqual(response.status_code, 200)
        self.assert_default_values_format(response.json(), {"parent": None})

    @parameterized.expand(
        [
            (["parent"], ["parent"]),
            # No default: absent, not null.
            (["name"], []),
            (["name", "parent"], FOLDER_DEFAULT_FIELDS),
        ]
    )
    def test_default_value_query_fields(self, query_fields, received_fields):
        response = self.do_request("GET", self.url_default_values, params={"fields": ",".join(query_fields)})

        self.assertEqual(response.status_code, 200)
        self.assert_default_values_format(response.json(), {"parent": None}, received_fields)

    @parameterized.expand(
        [
            ("user", [], 403),
            ("user", ["totem.documentfolder.create"], 200),
            ("user", ["totem.documentfolder.read", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            ("user", ["totem.document.create"], 403),
            ("apikey", [], 403),
            ("apikey", ["totem.documentfolder.create"], 200),
            ("apikey", ["totem.documentfolder.read", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
        ]
    )
    def test_default_value_access_rights(self, auth, permissions, status_code):
        if auth == "apikey":
            self.api_key.scope = permissions
            self.api_key.save()
        else:
            self.role.permissions = permissions
            self.role.save()

        response = self.do_request("GET", self.url_default_values, auth=auth)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Update Operation
    # ------------------------------------------

    @parameterized.expand(
        [
            ({"name": None}, 422, "name"),
            ({"parent": FOLDER_ID5}, 422, "parent"),
            ({"parent": FOLDER_RINGS_ID}, 422, "parent"),  # its own parent
            ({"parent": FOLDER_INBOX_ID}, 200, None),
            ({"parent": None}, 200, None),
        ]
    )
    def test_update_request_field_validation(self, extra_body, status_code, error_field):
        response = self.do_request("PATCH", self.url_detail, data={**self.payload_update, **extra_body})

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])

    def test_update_request_cycle(self):
        # Under its own grandchild: refused, and the paths are left as they were.
        response = self.do_request("PATCH", f"{self.url}{FOLDER_ARCHIVES_ID}/", data={"parent": FOLDER_RINGS_ID})

        self.assertEqual(response.status_code, 422)
        self.assertIn("This document folder cannot be moved under one of its own descendants", str(response.json()))
        self.assertEqual(DocumentFolder.objects.get(pk=FOLDER_ARCHIVES_ID).parent_path, f"{FOLDER_ARCHIVES_ID}/")

    def test_update_response(self):
        response = self.do_request("PATCH", self.url_detail, data=self.payload_update)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assert_api_format(data, DocumentFolder.objects.get(id=FOLDER_RINGS_ID))
        self.assertEqual(data["name"], "Rings of Power")

    def test_update_the_parent_recomputes_the_subtree(self):
        response = self.do_request("PATCH", f"{self.url}{FOLDER_COUNCIL_ID}/", data={"parent": FOLDER_INBOX_ID})

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["parent_path"], f"{FOLDER_INBOX_ID}/{FOLDER_COUNCIL_ID}/")
        # The child follows; the document stays in its folder.
        self.assertEqual(
            DocumentFolder.objects.get(pk=FOLDER_RINGS_ID).parent_path,
            f"{FOLDER_INBOX_ID}/{FOLDER_COUNCIL_ID}/{FOLDER_RINGS_ID}/",
        )
        self.assertEqual(Document.objects.get(pk=DOCUMENT_NOTES_ID).folder_id, FOLDER_COUNCIL_ID)

    @parameterized.expand(
        [
            ("a name", {"name": "Outbox"}, 422, ["name"]),
            # The value it holds: a record sent back unchanged.
            ("the same name", {"name": "Inbox"}, 200, []),
            # Moved like any folder.
            ("a parent", {"parent": FOLDER_ARCHIVES_ID}, 200, []),
        ]
    )
    def test_update_a_folder_of_a_project(self, label, body, status_code, error_fields):
        DocumentFolder.objects.filter(pk=FOLDER_INBOX_ID).update(
            project=Project.objects.create(code="INBOX", name="Inbox")
        )

        response = self.do_request("PATCH", f"{self.url}{FOLDER_INBOX_ID}/", data=body)

        self.assertEqual(response.status_code, status_code)
        if error_fields:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], error_fields)
        self.assertEqual(DocumentFolder.objects.get(pk=FOLDER_INBOX_ID).name, "Inbox")

    def test_delete_a_folder_of_a_project(self):
        # The project is archived instead.
        DocumentFolder.objects.filter(pk=FOLDER_INBOX_ID).update(
            project=Project.objects.create(code="INBOX", name="Inbox")
        )

        response = self.do_request("DELETE", f"{self.url}{FOLDER_INBOX_ID}/")

        self.assertEqual(response.status_code, 422)
        self.assertTrue(DocumentFolder.objects.filter(pk=FOLDER_INBOX_ID).exists())

    def test_update_not_found(self):
        response = self.do_request("PATCH", f"{self.url}{FOLDER_ID5}/", data=self.payload_update)

        self.assertEqual(response.status_code, 404)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.update"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.read", "totem.documentfolder.delete"], 403),
            (["totem.document.update"], 403),
        ]
    )
    def test_update_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("PATCH", self.url_detail, data=self.payload_update)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.update"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.read", "totem.documentfolder.delete"], 403),
            (["totem.document.update"], 403),
        ]
    )
    def test_update_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("PATCH", self.url_detail, auth="apikey", data=self.payload_update)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Delete Operation
    # ------------------------------------------

    def test_delete_response(self):
        response = self.do_request("DELETE", f"{self.url}{FOLDER_INBOX_ID}/")

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertFalse(DocumentFolder.objects.filter(pk=FOLDER_INBOX_ID).exists())

    @parameterized.expand(
        [
            # Holding a document: emptied first, the document is not deleted with it.
            (FOLDER_COUNCIL_ID, "Document.folder"),
            # Holding a folder.
            (FOLDER_ARCHIVES_ID, "DocumentFolder.parent"),
        ]
    )
    def test_delete_protected(self, pk, relation):
        response = self.do_request("DELETE", f"{self.url}{pk}/")

        self.assertEqual(response.status_code, 422)
        self.assertIn(relation, str(response.json()))
        self.assertTrue(DocumentFolder.objects.filter(pk=pk).exists())
        self.assertEqual(Document.objects.get(pk=DOCUMENT_NOTES_ID).folder_id, FOLDER_COUNCIL_ID)

    def test_delete_not_found(self):
        response = self.do_request("DELETE", f"{self.url}{FOLDER_ID5}/")

        self.assertEqual(response.status_code, 404)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.delete"], 204),
            (["totem.documentfolder.create", "totem.documentfolder.read", "totem.documentfolder.update"], 403),
            (["totem.document.delete"], 403),
        ]
    )
    def test_delete_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("DELETE", f"{self.url}{FOLDER_INBOX_ID}/")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.delete"], 204),
            (["totem.documentfolder.create", "totem.documentfolder.read", "totem.documentfolder.update"], 403),
            (["totem.document.delete"], 403),
        ]
    )
    def test_delete_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("DELETE", f"{self.url}{FOLDER_INBOX_ID}/", auth="apikey")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Utils
    # ------------------------------------------

    def do_request(self, method, url, auth="user", data=None, params=None):
        """ Call the API as Frodon (`auth="user"`) or as the API key (`"apikey"`).

        Frodon's token is minted on each call from the permissions his roles hold
        at that moment, as the login would.
        """
        if auth == "apikey":
            return self.do_api_key_request(url, method, self.api_key_secret, data=data, params=params or {})
        token = mint_access_token(self.user_frodon, get_user_scopes(self.user_frodon))
        return self.do_api_request(url, method, token, data=data, params=params or {})

    def assert_api_format(self, api_data, obj, fields=None):
        fields = fields or FOLDER_FIELDS

        if "id" in fields:
            self.assertEqual(api_data["id"], str(obj.id))
        if "name" in fields:
            self.assertEqual(api_data["name"], obj.name)
        if "parent" in fields:
            self.assertEqual(api_data["parent"], {"id": obj.parent.pk, "name": obj.parent.name} if obj.parent else None)
        if "parent_path" in fields:
            self.assertEqual(api_data["parent_path"], obj.parent_path)
        if "project" in fields:
            self.assertEqual(
                api_data["project"],
                {"id": obj.project.pk, "code": obj.project.code, "name": obj.project.name} if obj.project else None,
            )
        for name in ("create_date", "update_date"):
            if name in fields:
                self.assertEqual(datetime.fromisoformat(api_data[name]), getattr(obj, name))

        self.assertEqual(set(fields), set(api_data))

    def assert_default_values_format(self, api_data, values, fields=None):
        fields = FOLDER_DEFAULT_FIELDS if fields is None else fields

        for name in fields:
            self.assertEqual(api_data[name], values[name])

        self.assertEqual(set(fields), set(api_data))
