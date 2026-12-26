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
    CONTACT_ID2,
    CONTACT_SCOPES,
    PERMISSION_DENIED,
    CommonTestMixin,
)

BANK_ACCOUNT_ID4 = "01JC0000000000000000000099"  # matches no account
CONTACT_ID4 = "01JK0000000000000000000099"  # matches no contact

BANK_ACCOUNT_FIELDS = ["id", "contact", "sequence", "iban", "bic"]

# The fields of the creation body having a default; `iban` has none. `bic`,
# nullable, defaults to null.
BANK_ACCOUNT_DEFAULT_FIELDS = ["sequence", "bic"]
BANK_ACCOUNT_DEFAULT_VALUES = {"sequence": 10, "bic": None}


class ContactBankAccountAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ The bank accounts of a contact, nested under it: every route stays within
    the contact of the path.

    Under the scopes of the contacts: reading needs `totem.contact.read`, and every
    write `totem.contact.update`, an account being part of its contact.

    No access rule is registered on the contacts nor on their accounts: no
    `*_access_rules` tests.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = CONTACT_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = f"/api/v1/contacts/{CONTACT_ID1}/bank-accounts/"
        cls.url_detail = f"{cls.url}{BANK_ACCOUNT_ID1}/"
        cls.url_default_values = f"{cls.url}default-values/"
        cls.payload_create = {"iban": "NL91 ABNA 0417 1643 00", "bic": "abna nl 2a", "sequence": 3}
        cls.payload_update = {"iban": "GB29NWBK60161331926819", "bic": "NWBKGB2L", "sequence": 5}

    # ------------------------------------------
    # List Operation
    # ------------------------------------------

    def test_list_response(self):
        response = self.do_request("GET", self.url)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(data), {"count", "results", "next", "previous"})
        # The contact of the path only.
        self.assertEqual(data["count"], 2)
        self.assertEqual({item["id"] for item in data["results"]}, {BANK_ACCOUNT_ID1, BANK_ACCOUNT_ID2})

        for item in data["results"]:
            self.assert_api_format(item, ContactBankAccount.objects.get(id=item["id"]))

    def test_list_response_a_contact_without_account(self):
        response = self.do_request("GET", f"/api/v1/contacts/{CONTACT_ID4}/bank-accounts/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)

    @parameterized.expand(
        [
            ({"id": "not-a-ulid"}, "id"),
            # A record always has an id: `null` is no value here.
            ({"id": "null"}, "id"),
        ]
    )
    def test_list_invalid_filters(self, filters, error_field):
        response = self.do_request("GET", self.url, params=filters)

        self.assertEqual(response.status_code, 422)
        # The last name in `loc`: a multi-valued filter puts the index of the faulty item after it.
        self.assertEqual([[part for part in detail["loc"] if isinstance(part, str)][-1] for detail in response.json()["detail"]], [error_field])

    @parameterized.expand(
        [
            ([], ["sequence", "id"]),  # default
            (["sequence"], ["sequence", "id"]),
            (["-sequence"], ["-sequence", "id"]),
            (["iban"], ["iban", "id"]),
            (["-iban"], ["-iban", "id"]),
        ]
    )
    def test_list_ordering(self, ordering_fields, order_by):
        params = {"ordering": ",".join(ordering_fields)} if ordering_fields else {}

        response = self.do_request("GET", self.url, params=params)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            list(
                ContactBankAccount.objects.filter(contact_id=CONTACT_ID1)
                .order_by(*order_by)
                .values_list("pk", flat=True)
            ),
        )

    # The query counts include the one minting the token reads the roles with.
    @parameterized.expand(
        [
            ([], BANK_ACCOUNT_FIELDS, 6),  # default means all fields: the contact prefetched
            (["contact"], ["id", "contact"], 6),  # `id` is always returned
            (["iban", "bic"], ["id", "iban", "bic"], 5),
        ]
    )
    def test_list_query_fields(self, query_fields, received_fields, query_count):
        params = {"fields": ",".join(query_fields)} if query_fields else {}

        with self.assertNumQueries(query_count):
            response = self.do_request("GET", self.url, params=params)
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["count"], 2)
        for item in data["results"]:
            self.assert_api_format(item, ContactBankAccount.objects.get(pk=item["id"]), received_fields)

    @parameterized.expand(
        [
            (["not_existing_field"],),
            (["not_existing_field", "contact"],),  # with a relation
            (["not_existing_field", "iban"],),
            (["contact_id"],),  # the column of a relation is not a public token
        ]
    )
    def test_list_invalid_query_fields(self, query_fields):
        response = self.do_request("GET", self.url, params={"fields": ",".join(query_fields)})

        self.assertEqual(response.status_code, 422)

    @parameterized.expand(
        [
            ("iban", "be71", [BANK_ACCOUNT_ID1]),
            ("bic", "geba", [BANK_ACCOUNT_ID1]),
            ("both accounts", "7", [BANK_ACCOUNT_ID1, BANK_ACCOUNT_ID2]),
            # Aragorn's IBAN: the path wins, nothing is listed.
            ("another contacts", "DE89", []),
            ("nothing", "XX", []),
        ]
    )
    def test_list_searching(self, label, search, expected_pks):
        response = self.do_request("GET", self.url, params={"search": search})

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.json()["results"]}, set(expected_pks))

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.read"], 200),
            (["totem.contact.create", "totem.contact.update", "totem.contact.delete"], 403),
            (["totem.contacttag.read"], 403),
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
            (["totem.contact.read"], 200),
            (["totem.contact.create", "totem.contact.update", "totem.contact.delete"], 403),
            (["totem.contacttag.read"], 403),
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
        self.assert_api_format(response.json(), ContactBankAccount.objects.get(pk=BANK_ACCOUNT_ID1))

    def test_retrieve_response_without_bic(self):
        response = self.do_request("GET", f"{self.url}{BANK_ACCOUNT_ID2}/")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["bic"])
        self.assert_api_format(response.json(), ContactBankAccount.objects.get(pk=BANK_ACCOUNT_ID2))

    @parameterized.expand(
        [
            ("unknown", BANK_ACCOUNT_ID4),
            # Within the contact of the path only.
            ("another_contacts", BANK_ACCOUNT_ID3),
        ]
    )
    def test_retrieve_not_found(self, label, pk):
        response = self.do_request("GET", f"{self.url}{pk}/")

        self.assertEqual(response.status_code, 404)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.read"], 200),
            (["totem.contact.create", "totem.contact.update", "totem.contact.delete"], 403),
            (["totem.contacttag.read"], 403),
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
            (["totem.contact.read"], 200),
            (["totem.contact.create", "totem.contact.update", "totem.contact.delete"], 403),
            (["totem.contacttag.read"], 403),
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
            ({"iban": None}, 422, "iban"),
            ({"iban": ""}, 422, "iban"),
            ({"iban": "NL91ABNA0417164301"}, 422, "iban"),  # wrong check digits
            ({"iban": "XX07539007547034"}, 422, "iban"),  # unknown country
            ({"bic": "ABNANL"}, 422, "bic"),
            ({"bic": "ABNA*L2A"}, 422, "bic"),
            ({"sequence": None}, 422, "sequence"),
            # Already an account of Sam, typed otherwise: the same account.
            ({"iban": "be71 0961 2345 6769"}, 422, "__all__"),
            ({"bic": None}, 201, None),
            ({"bic": "  "}, 201, None),  # blank is no BIC
        ]
    )
    def test_create_request_field_validation(self, extra_body, status_code, error_field):
        response = self.do_request("POST", self.url, data={**self.payload_create, **extra_body})

        self.assertEqual(response.status_code, status_code)
        if status_code == 422:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])

    def test_create_response(self):
        response = self.do_request("POST", self.url, data=self.payload_create)
        data = response.json()

        self.assertEqual(response.status_code, 201)
        obj = ContactBankAccount.objects.get(id=data["id"])
        self.assert_api_format(data, obj)
        # Stored in their electronic form.
        self.assertEqual(
            (obj.contact_id, obj.iban, obj.bic, obj.sequence), (CONTACT_ID1, "NL91ABNA0417164300", "ABNANL2A", 3)
        )

    def test_create_the_account_of_another_contact(self):
        # A joint account: the unicity is per contact.
        response = self.do_request(
            "POST", f"/api/v1/contacts/{CONTACT_ID2}/bank-accounts/", data={"iban": "BE71096123456769"}
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(ContactBankAccount.objects.filter(iban="BE71096123456769").count(), 2)

    def test_create_ignores_a_contact_in_the_body(self):
        response = self.do_request("POST", self.url, data={**self.payload_create, "contact": CONTACT_ID2})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(ContactBankAccount.objects.get(pk=response.json()["id"]).contact_id, CONTACT_ID1)

    def test_create_under_an_unknown_contact(self):
        response = self.do_request("POST", f"/api/v1/contacts/{CONTACT_ID4}/bank-accounts/", data=self.payload_create)

        self.assertEqual(response.status_code, 422)
        self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], ["contact"])
        self.assertFalse(ContactBankAccount.objects.filter(iban="NL91ABNA0417164300").exists())

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.update"], 201),
            # Creating an account is not creating a contact.
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.update"], 403),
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
            (["totem.contact.update"], 201),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.update"], 403),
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
            ({"fields": "iban,sequence"}, 200, None),
            ({"fields": "id"}, 422, "fields"),  # not a field of the creation
            # In the service's creation, not in the body: the path sets it.
            ({"fields": "contact"}, 422, "fields"),
        ]
    )
    def test_default_value_request(self, params, status_code, error_field):
        response = self.do_request("GET", self.url_default_values, params=params)

        self.assertEqual(response.status_code, status_code)
        if error_field:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])

    @parameterized.expand(
        [
            ("user",),
            ("apikey",),
        ]
    )
    def test_default_value_response(self, auth):
        response = self.do_request("GET", self.url_default_values, auth=auth)

        self.assertEqual(response.status_code, 200)
        self.assert_default_values_format(response.json(), BANK_ACCOUNT_DEFAULT_VALUES)

    @parameterized.expand(
        [
            (["sequence"], ["sequence"]),
            (["bic"], ["bic"]),
            # No default: absent, not null.
            (["iban"], []),
            (["iban", "bic", "sequence"], BANK_ACCOUNT_DEFAULT_FIELDS),
        ]
    )
    def test_default_value_query_fields(self, query_fields, received_fields):
        response = self.do_request("GET", self.url_default_values, params={"fields": ",".join(query_fields)})

        self.assertEqual(response.status_code, 200)
        self.assert_default_values_format(response.json(), BANK_ACCOUNT_DEFAULT_VALUES, received_fields)

    @parameterized.expand(
        [
            ("user", [], 403),
            ("user", ["totem.contact.update"], 200),
            ("user", ["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            ("user", ["totem.contacttag.update"], 403),
            ("apikey", [], 403),
            ("apikey", ["totem.contact.update"], 200),
            ("apikey", ["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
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
            ({"iban": None}, 422, "iban"),
            ({"iban": "GB29NWBK60161331926818"}, 422, "iban"),  # wrong check digits
            ({"bic": "NWBK"}, 422, "bic"),
            # Sam's other account.
            ({"iban": "FR76 3000 6000 0112 3456 7890 189"}, 422, "__all__"),
            ({"bic": None}, 200, None),
            ({"iban": "gb29 nwbk 6016 1331 9268 19"}, 200, None),
        ]
    )
    def test_update_request_field_validation(self, extra_body, status_code, error_field):
        response = self.do_request("PATCH", self.url_detail, data={**self.payload_update, **extra_body})

        self.assertEqual(response.status_code, status_code)
        if status_code == 422:
            self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [error_field])

    def test_update_response(self):
        response = self.do_request("PATCH", self.url_detail, data=self.payload_update)

        self.assertEqual(response.status_code, 200)
        obj = ContactBankAccount.objects.get(pk=BANK_ACCOUNT_ID1)
        self.assert_api_format(response.json(), obj)
        self.assertEqual((obj.iban, obj.bic, obj.sequence), ("GB29NWBK60161331926819", "NWBKGB2L", 5))

    def test_update_ignores_a_contact_in_the_body(self):
        # An account does not move to another holder.
        response = self.do_request("PATCH", self.url_detail, data={"contact": CONTACT_ID2})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ContactBankAccount.objects.get(pk=BANK_ACCOUNT_ID1).contact_id, CONTACT_ID1)

    def test_update_another_contacts_account(self):
        response = self.do_request("PATCH", f"{self.url}{BANK_ACCOUNT_ID3}/", data={"bic": None})

        self.assertEqual(response.status_code, 404)
        self.assertEqual(ContactBankAccount.objects.get(pk=BANK_ACCOUNT_ID3).bic, "DEUTDEFF500")

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.update"], 200),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.update"], 403),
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
            (["totem.contact.update"], 200),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.update"], 403),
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
        response = self.do_request("DELETE", self.url_detail)

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(
            set(ContactBankAccount.objects.values_list("pk", flat=True)), {BANK_ACCOUNT_ID2, BANK_ACCOUNT_ID3}
        )

    def test_delete_another_contacts_account(self):
        response = self.do_request("DELETE", f"{self.url}{BANK_ACCOUNT_ID3}/")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(ContactBankAccount.objects.filter(pk=BANK_ACCOUNT_ID3).exists())

    def test_delete_the_contact(self):
        # The accounts go with their contact.
        response = self.do_request("DELETE", f"/api/v1/contacts/{CONTACT_ID1}/")

        self.assertEqual(response.status_code, 204)
        self.assertEqual(set(ContactBankAccount.objects.values_list("pk", flat=True)), {BANK_ACCOUNT_ID3})

    @parameterized.expand(
        [
            ([], 403),
            # Deleting an account is updating its contact, not deleting one.
            (["totem.contact.update"], 204),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.delete"], 403),
        ]
    )
    def test_delete_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("DELETE", self.url_detail)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.contact.update"], 204),
            (["totem.contact.create", "totem.contact.read", "totem.contact.delete"], 403),
            (["totem.contacttag.delete"], 403),
        ]
    )
    def test_delete_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("DELETE", self.url_detail, auth="apikey")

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
        fields = fields or BANK_ACCOUNT_FIELDS

        if "id" in fields:
            self.assertEqual(api_data["id"], str(obj.id))
        if "contact" in fields:
            self.assertEqual(
                api_data["contact"],
                {"id": obj.contact.pk, "display_name": obj.contact.display_name, "is_company": obj.contact.is_company},
            )
        if "sequence" in fields:
            self.assertEqual(api_data["sequence"], obj.sequence)
        if "iban" in fields:
            self.assertEqual(api_data["iban"], obj.iban)
        if "bic" in fields:
            self.assertEqual(api_data["bic"], obj.bic)

        self.assertEqual(set(fields), set(api_data))

    def assert_default_values_format(self, api_data, values, fields=None):
        fields = BANK_ACCOUNT_DEFAULT_FIELDS if fields is None else fields

        for name in fields:
            self.assertEqual(api_data[name], values[name])

        self.assertEqual(set(fields), set(api_data))
