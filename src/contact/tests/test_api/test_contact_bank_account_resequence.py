import json

from django.test import TestCase
from parameterized import parameterized

from authentication.testing import mint_access_token
from contact.models import ContactBankAccount
from core.testing import APITestCaseMixin
from user.access_rights import get_user_scopes

from .common import (
    BANK_ACCOUNT_ID1,
    BANK_ACCOUNT_ID2,
    BANK_ACCOUNT_ID3,
    CONTACT_ID1,
    CONTACT_SCOPES,
    PERMISSION_DENIED,
    CommonTestMixin,
)

BANK_ACCOUNT_ID4 = "01JC0000000000000000000099"  # matches no account

# As `CommonTestMixin` leaves them.
SEQUENCES = {BANK_ACCOUNT_ID1: 1, BANK_ACCOUNT_ID2: 2, BANK_ACCOUNT_ID3: 10}


class ContactBankAccountResequenceAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ `/resequence/` ranks the accounts of the contact of the path, and only them.

    It requires `totem.contact.update`: ranking the accounts is updating them.

    No access rule is registered on the contacts nor on their accounts: no
    `*_access_rules` tests.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = CONTACT_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = f"/api/v1/contacts/{CONTACT_ID1}/bank-accounts/resequence/"
        cls.payload = {"ids": [BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID1]}

    # ------------------------------------------
    # Resequence
    # ------------------------------------------

    @parameterized.expand(
        [
            ("reversed", {"ids": [BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID1]}, 201, None,
             {BANK_ACCOUNT_ID2: 1, BANK_ACCOUNT_ID1: 2}),
            # Only the records given are numbered.
            ("partial", {"ids": [BANK_ACCOUNT_ID2]}, 201, None, {BANK_ACCOUNT_ID2: 1}),
            ("empty", {"ids": []}, 201, None, {}),
            ("offset", {"ids": [BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID1], "offset": 20}, 201, None,
             {BANK_ACCOUNT_ID2: 21, BANK_ACCOUNT_ID1: 22}),
            ("unknown_pk", {"ids": [BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID4]}, 422, "ids", {}),
            ("repeated_pk", {"ids": [BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID2]}, 422, "ids", {}),
            # Aragorn's account, through Sam's path.
            ("another_contacts", {"ids": [BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID3]}, 422, "ids", {}),
            ("no_ids", {"offset": 0}, 422, "ids", {}),
            ("negative_offset", {"ids": [BANK_ACCOUNT_ID2], "offset": -1}, 422, "offset", {}),
        ]
    )
    def test_resequence_request(self, label, payload, status_code, error_field, renumbered):
        response = self.do_request("POST", self.url, data=json.dumps(payload))

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual(response.json()["detail"][0]["loc"][:3], ["body", "request_body", error_field])
        # A refused request writes nothing; another contact's account is never touched.
        self.assertEqual(dict(ContactBankAccount.objects.values_list("id", "sequence")), {**SEQUENCES, **renumbered})

    def test_resequence_response(self):
        response = self.do_request("POST", self.url, data=json.dumps(self.payload))

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.content, b"")

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.update"], 201),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.update"], 403),
        ]
    )
    def test_resequence_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", self.url, data=json.dumps(self.payload))

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.update"], 201),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.update"], 403),
        ]
    )
    def test_resequence_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("POST", self.url, auth="apikey", data=json.dumps(self.payload))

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
