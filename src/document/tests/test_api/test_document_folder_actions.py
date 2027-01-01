from django.test import TestCase
from parameterized import parameterized

from authentication.testing import mint_access_token
from core.testing import APITestCaseMixin
from document.models import DocumentFolder
from project.models import Project
from user.access_rights import get_user_scopes

from .common import (
    FOLDER_ARCHIVES_ID,
    FOLDER_COUNCIL_ID,
    FOLDER_INBOX_ID,
    FOLDER_RINGS_ID,
    FOLDER_SCOPES,
    PERMISSION_DENIED,
    CommonTestMixin,
)

FOLDER_ID5 = "01JF0000000000000000000099"  # matches no folder

# The folders of `CommonTestMixin`, as the route nests them, the siblings by name.
RINGS = {"id": FOLDER_RINGS_ID, "name": "Rings", "project": None, "children": []}
COUNCIL = {"id": FOLDER_COUNCIL_ID, "name": "Council", "project": None, "children": [RINGS]}
ARCHIVES = {"id": FOLDER_ARCHIVES_ID, "name": "Archives of Rivendell", "project": None, "children": [COUNCIL]}
INBOX = {"id": FOLDER_INBOX_ID, "name": "Inbox", "project": None, "children": []}

PROJECT_INBOX_ID = "01JR0000000000000000000001"


class DocumentFolderActionsAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ `GET /document/folders/tree/`: the folders as trees, nested; every tree,
    or the one of `?root=`. Always a list.

    No `*_access_rules` tests: no `BaseRule` is registered for `DocumentFolder`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = FOLDER_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/document/folders/tree/"

    # ------------------------------------------
    # Tree
    # ------------------------------------------

    # The query counts start with two, minting the token and authenticating it:
    # all a malformed `root` costs, refused before any read of the folders.
    @parameterized.expand(
        [
            # The roles of the environment, then every folder.
            ("every tree", {}, 200, 4, [ARCHIVES, INBOX]),
            # The root's path first, then its tree.
            ("the tree of a root", {"root": FOLDER_ARCHIVES_ID}, 200, 5, [ARCHIVES]),
            # An inner folder is the root of its own tree: no parent in it.
            ("the tree of an inner folder", {"root": FOLDER_COUNCIL_ID}, 200, 5, [COUNCIL]),
            ("a leaf", {"root": FOLDER_RINGS_ID}, 200, 5, [RINGS]),
            # Not an empty list: a folder that does not exist is not an empty one.
            ("an unknown root", {"root": FOLDER_ID5}, 404, 4, None),
            ("a malformed root", {"root": "rivendell"}, 422, 2, None),
        ]
    )
    def test_tree_request(self, label, params, status_code, query_count, expected):
        with self.assertNumQueries(query_count):
            response = self.do_request("GET", self.url, params=params)

        self.assertEqual(response.status_code, status_code)
        if status_code == 200:
            self.assertEqual(response.json(), expected)
        elif status_code == 422:
            self.assertEqual([detail["loc"] for detail in response.json()["detail"]], [["query", "root"]])

    def test_tree_response(self):
        # A folder moved through the API: the tree reads the paths it left, the
        # siblings by name whatever the order they were created in.
        self.do_request("PATCH", f"/api/v1/document/folders/{FOLDER_RINGS_ID}/", data={"parent": FOLDER_ARCHIVES_ID})
        created = self.do_request("POST", "/api/v1/document/folders/", data={"name": "Annals", "parent": FOLDER_INBOX_ID}).json()

        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [
                {
                    **ARCHIVES,
                    "children": [{**COUNCIL, "children": []}, RINGS],
                },
                {**INBOX, "children": [{"id": created["id"], "name": "Annals", "project": None, "children": []}]},
            ],
        )

    def test_tree_response_with_a_project(self):
        # Loaded with the tree: no query more.
        project = Project.objects.create(id=PROJECT_INBOX_ID, code="INBOX", name="Inbox")
        DocumentFolder.objects.filter(pk=FOLDER_INBOX_ID).update(project=project)

        with self.assertNumQueries(4):
            response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [ARCHIVES, {**INBOX, "project": {"id": PROJECT_INBOX_ID, "code": "INBOX", "name": "Inbox"}}],
        )

    def test_tree_is_not_the_retrieve_of_an_id(self):
        # Registered before `/{id}/`: otherwise the retrieve of the id "tree".
        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.documentfolder.read"], 200),
            (["totem.documentfolder.create", "totem.documentfolder.update", "totem.documentfolder.delete"], 403),
            (["totem.document.read"], 403),
        ]
    )
    def test_tree_user_access_rights(self, permissions, status_code):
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
    def test_tree_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url, auth="apikey")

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
