from django.test import TestCase
from parameterized import parameterized

from authentication.testing import mint_access_token
from base.models import ConfigurationParameter
from core.testing import APITestCaseMixin
from user.access_rights import get_user_scopes

from .common import CommonTestMixin


class ContactConfigurationAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ The configuration parameters `contact` declares, through `/configuration/`.

    Only what is particular to them: the routes themselves, their scopes and the
    other kinds of parameter are tested in `base`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.role.permissions = ["totem.configuration.read", "totem.configuration.update"]
        cls.role.rules = []
        cls.role.save()

        cls.url = "/api/v1/configuration/"

    # ------------------------------------------
    # Default Country
    # ------------------------------------------

    def test_default_country_response(self):
        response = self.do_request("GET", self.url, params={"fields": "contact_default_country"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"contact_default_country": None})

    @parameterized.expand(
        [
            ("country", "GD", 200),
            ("unset", None, 200),
            ("unknown country", "MO", 422),
            ("malformed code", "Mordor", 422),
        ]
    )
    def test_default_country_request(self, label, value, status_code):
        response = self.do_request("PATCH", self.url, data={"contact_default_country": value})

        self.assertEqual(response.status_code, status_code)
        if status_code == 200:
            self.assertEqual(response.json()["contact_default_country"], value)
            row = ConfigurationParameter.objects.get(key="contact_default_country")
            self.assertEqual((row.field_type, row.related_model), ("many2one", "base.country"))
        else:
            self.assertEqual(
                [error["loc"] for error in response.json()["detail"]],
                [["body", "request_body", "contact_default_country"]],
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
