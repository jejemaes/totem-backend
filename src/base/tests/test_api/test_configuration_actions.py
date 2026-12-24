from django.test import Client, TestCase
from parameterized import parameterized

from authentication.testing import mint_access_token
from base.models import ConfigurationParameter
from core.testing import APITestCaseMixin
from core.tests.computed_app.config import DEFAULT_VALUES
from core.tests.computed_app.models import Category, Tag
from totem.api import api_v1
from user.access_rights import get_user_scopes
from user.tests.test_api.common import CommonTestMixin

CONFIGURATION_SCOPES = ["totem.configuration.read", "totem.configuration.update"]
PERMISSION_DENIED = {"detail": ["You do not have permission to perform this action."]}

CATEGORY_SHIRE_ID = 1
TAG_RING_ID = 1
TAG_SWORD_ID = 2


class ConfigurationActionsAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ The configuration parameters, read and written at once.

    A controller with no model and two routes, over the parameters the test app
    declares (`core.tests.computed_app.config`). No `*_access_rules` tests: no rule
    is registered for `ConfigurationParameter`. The rules of a relation's target are
    tested on the service.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        Category.objects.bulk_create([Category(id=CATEGORY_SHIRE_ID, name="Shire")])
        Tag.objects.bulk_create([Tag(id=TAG_RING_ID, name="Ring"), Tag(id=TAG_SWORD_ID, name="Sword")])

        cls.role.permissions = CONFIGURATION_SCOPES
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/configuration/"

    # ------------------------------------------
    # Read
    # ------------------------------------------

    def test_configuration_read_response(self):
        ConfigurationParameter.objects.bulk_create([
            ConfigurationParameter(key="test_rate", value='"3.50"', field_type="decimal"),
            ConfigurationParameter(key="test_tags", value=f'["{TAG_RING_ID}"]', field_type="many2many", related_model="computed_app.tag"),
        ])

        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, 200)
        # The parameters of the test app; the other apps installed register their own.
        data = {key: value for key, value in response.json().items() if key in DEFAULT_VALUES}
        self.assertEqual(data, {**DEFAULT_VALUES, "test_rate": "3.50", "test_tags": [str(TAG_RING_ID)]})

    @parameterized.expand(
        [
            ("one", "test_limit", 200, {"test_limit": 9}),
            ("two", "test_limit,test_tags", 200, {"test_limit": 9, "test_tags": []}),
            # Rendered: `exclude_unset` drops what is left out, not what is null.
            ("a null one", "test_mode", 200, {"test_mode": None}),
            ("unknown", "test_limit,sauron", 422, None),
        ]
    )
    def test_configuration_read_request(self, label, fields, status_code, expected):
        response = self.do_request("GET", self.url, params={"fields": fields})

        self.assertEqual(response.status_code, status_code)
        if expected is not None:
            self.assertEqual(response.json(), expected)

    def test_configuration_read_openapi(self):
        """ The schema documents every registered parameter, typed by its field. """
        schemas = api_v1.get_openapi_schema()["components"]["schemas"]
        self.assertLessEqual(set(DEFAULT_VALUES), set(schemas["ConfigurationSchema"]["properties"]))
        properties = schemas["ConfigurationUpdateSchema"]["properties"]
        self.assertLessEqual(set(DEFAULT_VALUES), set(properties))
        self.assertEqual(properties["test_limit"]["type"], "integer")
        self.assertEqual(properties["test_tags"]["type"], "array")

    @parameterized.expand(
        [
            ([], 403),
            (["totem.configuration.read"], 200),
            (["totem.configuration.update"], 403),
            (["totem.country.read"], 403),
        ]
    )
    def test_configuration_read_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.configuration.read"], 200),
            (["totem.configuration.update"], 403),
            (["totem.country.read"], 403),
        ]
    )
    def test_configuration_read_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("GET", self.url, auth="apikey")

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    def test_configuration_read_unauthenticated(self):
        self.assertEqual(Client().get(self.url).status_code, 401)

    # ------------------------------------------
    # Update
    # ------------------------------------------

    @parameterized.expand(
        [
            ("empty", {}, 200, None),
            ("valid", {"test_limit": 42, "test_mode": "ring"}, 200, None),
            ("null into a nullable one", {"test_mode": None}, 200, None),
            ("wrong type", {"test_limit": "nine"}, 422, ["test_limit"]),
            ("validator", {"test_limit": 101}, 422, ["test_limit"]),
            ("choice", {"test_mode": "staff"}, 422, ["test_mode"]),
            ("null into a non nullable one", {"test_limit": None}, 422, ["test_limit"]),
            ("unknown relation", {"test_category": 999}, 422, ["test_category"]),
            ("unknown many2many", {"test_tags": ["999"]}, 422, ["test_tags"]),
        ]
    )
    def test_configuration_update_request(self, label, payload, status_code, error_fields):
        response = self.do_request("PATCH", self.url, data=payload)

        self.assertEqual(response.status_code, status_code)
        if error_fields:
            self.assertEqual(
                [error["loc"] for error in response.json()["detail"]],
                [["body", "request_body", field] for field in error_fields],
            )
            self.assertFalse(ConfigurationParameter.objects.exists())

    def test_configuration_update_unknown_parameter(self):
        # Not a parameter: ignored as any field a body does not declare, and stored
        # nowhere.
        response = self.do_request("PATCH", self.url, data={"sauron": "ring"})

        self.assertEqual(response.status_code, 200)
        self.assertFalse(ConfigurationParameter.objects.exists())

    def test_configuration_update_response(self):
        payload = {
            "test_limit": 42,
            "test_rate": "3.5",
            "test_start_date": "3019-03-25",
            "test_category": CATEGORY_SHIRE_ID,
            "test_tags": [str(TAG_SWORD_ID), str(TAG_RING_ID)],
        }

        response = self.do_request("PATCH", self.url, data=payload)

        self.assertEqual(response.status_code, 200)
        # Every parameter, the ones not written included.
        data = {key: value for key, value in response.json().items() if key in DEFAULT_VALUES}
        self.assertEqual(data, {**DEFAULT_VALUES, **payload})
        self.assertEqual(
            dict(ConfigurationParameter.objects.values_list("key", "value")),
            {
                "test_limit": "42",
                "test_rate": '"3.5"',
                "test_start_date": '"3019-03-25"',
                "test_category": str(CATEGORY_SHIRE_ID),
                "test_tags": f'["{TAG_SWORD_ID}","{TAG_RING_ID}"]',
            },
        )

        # Read back as written.
        self.assertEqual(self.do_request("GET", self.url).json(), response.json())

    @parameterized.expand(
        [
            ([], 403),
            (["totem.configuration.update"], 200),
            (["totem.configuration.read"], 403),
            (["totem.country.read"], 403),
        ]
    )
    def test_configuration_update_user_access_rights(self, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("PATCH", self.url, data={"test_limit": 42})

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(ConfigurationParameter.objects.exists(), status_code == 200)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            ([], 403),
            (["totem.configuration.update"], 200),
            (["totem.configuration.read"], 403),
            (["totem.country.read"], 403),
        ]
    )
    def test_configuration_update_apikey_access_rights(self, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("PATCH", self.url, data={"test_limit": 42}, auth="apikey")

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(ConfigurationParameter.objects.exists(), status_code == 200)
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
