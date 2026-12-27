from django.test import TestCase
from parameterized import parameterized

from authentication.testing import mint_access_token
from base.models import ConfigurationParameter
from core.testing import APITestCaseMixin
from user.access_rights import get_user_scopes
from user.tests.test_api.common import CommonTestMixin


class BaseConfigurationAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ The configuration parameters `base` declares, through `/configuration/`.

    Only what is particular to them: the routes themselves, their scopes and the
    other kinds of parameter are tested in `test_configuration_actions`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = ["totem.configuration.read", "totem.configuration.update"]
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/configuration/"

    # ------------------------------------------
    # Default Currency
    # ------------------------------------------

    def test_default_currency_response(self):
        response = self.do_request("GET", self.url, params={"fields": "base_default_currency"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"base_default_currency": "EUR"})

    @parameterized.expand(
        [
            ("currency", "USD", 200),
            ("unset", None, 422),
            ("unknown currency", "XYZ", 422),
            ("lowercase code", "usd", 422),
        ]
    )
    def test_default_currency_request(self, label, value, status_code):
        response = self.do_request("PATCH", self.url, data={"base_default_currency": value})

        self.assertEqual(response.status_code, status_code)
        if status_code == 200:
            self.assertEqual(response.json()["base_default_currency"], value)
            row = ConfigurationParameter.objects.get(key="base_default_currency")
            self.assertEqual((row.value, row.field_type), (f'"{value}"', "string"))
        else:
            self.assertEqual(
                [error["loc"] for error in response.json()["detail"]],
                [["body", "request_body", "base_default_currency"]],
            )
            self.assertFalse(ConfigurationParameter.objects.exists())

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
