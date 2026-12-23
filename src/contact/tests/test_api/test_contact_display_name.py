from django.test import TestCase
from parameterized import parameterized

from authentication.testing import mint_access_token
from contact.models import Contact
from core.testing import APITestCaseMixin
from user.access_rights import get_user_scopes

from .common import (
    CONTACT_COMPANY_ID,
    CONTACT_ID1,
    CONTACT_ID2,
    CONTACT_ID3,
    CONTACT_SCOPES,
    PERMISSION_DENIED,
    CommonTestMixin,
)


class ContactDisplayNameAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ No `*_access_rules` tests: no `BaseRule` is registered for `Contact`. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = CONTACT_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/contacts/display-name/"
        cls.ids = f"{CONTACT_COMPANY_ID},{CONTACT_ID1},{CONTACT_ID3}"

    # ------------------------------------------
    # Display Name
    # ------------------------------------------

    @parameterized.expand(
        [
            # The order asked is the order returned.
            (f"{CONTACT_ID2},{CONTACT_ID1}", 200, [CONTACT_ID2, CONTACT_ID1]),
            (f"{CONTACT_ID1},{CONTACT_ID2}", 200, [CONTACT_ID1, CONTACT_ID2]),
            # Blanks around the ids and empty items are dropped.
            (f" {CONTACT_ID3} ,,", 200, [CONTACT_ID3]),
            # An unknown id is absent, not an error.
            (f"{CONTACT_ID1},01JK0000000000000000000099", 200, [CONTACT_ID1]),
            ("", 200, []),
            # A malformed id is the client's mistake.
            (f"{CONTACT_ID1},hobbit", 422, None),
            # Missing altogether.
            (None, 422, None),
        ]
    )
    def test_display_name_request(self, ids, status_code, expected_pks):
        params = {"id": ids} if ids is not None else {}

        response = self.do_request("GET", self.url, params=params)

        self.assertEqual(response.status_code, status_code)
        if status_code == 200:
            self.assertEqual([item["id"] for item in response.json()], expected_pks)
        else:
            self.assertEqual(response.json()["detail"][0]["loc"][:2], ["query", "id"])

    def test_display_name_response(self):
        response = self.do_request("GET", self.url, params={"id": self.ids})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 3)
        for item in response.json():
            self.assert_api_format(item, Contact.objects.get(pk=item["id"]))

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.read"], 200),
            (["totem.contact.create", "totem.contact.update", "totem.contact.delete"], 403),
            (["totem.contacttag.read"], 403),
        ]
    )
    def test_display_name_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("GET", self.url, params={"id": self.ids})

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.read"], 200),
            (["totem.contact.create", "totem.contact.update", "totem.contact.delete"], 403),
            (["totem.contacttag.read"], 403),
        ]
    )
    def test_display_name_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url, auth="apikey", params={"id": self.ids})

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

    def assert_api_format(self, api_data, obj):
        self.assertEqual(
            api_data, {"id": obj.pk, "display_name": obj.display_name, "is_company": obj.is_company}
        )
