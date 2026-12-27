from django.test import Client, TestCase, override_settings

from base.models import ConfigurationParameter
from core.testing import APITestCaseMixin
from user.tests.test_api.common import CommonTestMixin


class SystemAPITest(CommonTestMixin, APITestCaseMixin, TestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        # No scope at all: being authenticated is the whole requirement.
        cls.user_access_token_frodon.scope = ""
        cls.user_access_token_frodon.save()

        cls.url = "/api/v1/system/"

    @override_settings(VAT_CBEAPI_KEY="some-key")
    def test_read_vat_api_set_up(self):
        response = self.do_api_request(self.url, "GET", self.user_access_token_frodon.token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"vat_api_setup": True, "default_currency": "EUR"})

    @override_settings(VAT_CBEAPI_KEY=None)
    def test_read_vat_api_not_set_up(self):
        response = self.do_api_request(self.url, "GET", self.user_access_token_frodon.token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"vat_api_setup": False, "default_currency": "EUR"})

    def test_read_default_currency_configured(self):
        # Read without the configuration read scope, which Frodon does not hold.
        ConfigurationParameter.objects.create(key="base_default_currency", value='"USD"', field_type="string")

        response = self.do_api_request(self.url, "GET", self.user_access_token_frodon.token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["default_currency"], "USD")

    def test_read_without_credentials(self):
        response = Client().get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_read_with_api_key(self):
        # `IsAuthenticated` wants a user acting, and an API key has none.
        response = self.do_api_key_request(self.url, "GET", self.api_key_secret)

        self.assertEqual(response.status_code, 403)
