from unittest.mock import patch

import httpx
from django.test import Client, TestCase, override_settings

from base.models import Country
from contact.cbe import CbeClient
from core.testing import APITestCaseMixin

from .common import PERMISSION_DENIED, CommonTestMixin

# Valid check digits (97 - 01234567 % 97 = 49): the path schema refuses others.
VAT = "BE0123456749"
VAT_DIGITS = "0123456749"


def company(denomination="ACME COMPANY", cbe_number_formatted="0123.456.749", status="active", **address):
    """ A `CompanyResource` of the CBE API, reduced to what the lookup reads. """
    return {
        "cbe_number": int(cbe_number_formatted.replace(".", "")),
        "cbe_number_formatted": cbe_number_formatted,
        "denomination": denomination,
        "status": status,
        "address": {
            "street": "Rue de la Loi",
            "street_number": "16",
            "box": None,
            "post_code": "1000",
            "city": "Bruxelles",
            "country_code": "BE",
            **address,
        },
        "contact_infos": {"email": "contact@acme.be", "phone": "+32 2 123 45 67", "web": None},
    }


@override_settings(VAT_CBEAPI_KEY="test-key")
class ContactCompanyLookupAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ The register is faked at the transport: the request httpx builds, headers
    and query string included, is the one checked. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.country_belgium = Country.objects.create(code="BE", name="Belgium")

        cls.url_vat = f"/api/v1/contacts/company/vat/{VAT}/"
        cls.url_name = "/api/v1/contacts/company/name/"

    def setUp(self):
        super().setUp()
        self.requests = []
        self.respond = lambda request: httpx.Response(404, json={"errors": [{"message": "Company not found"}]})

        def handler(request):
            self.requests.append(request)
            return self.respond(request)

        patcher = patch.object(CbeClient, "transport", httpx.MockTransport(handler))
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, url, **params):
        return self.do_api_request(url, "GET", self.user_access_token_frodon.token, params=params)

    # ------------------------------------------
    # By VAT Number
    # ------------------------------------------

    def test_by_vat_found(self):
        self.respond = lambda request: httpx.Response(200, json={"data": company(box="3")})

        response = self.get(self.url_vat)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{
            "id": None,
            "is_company": True,
            "display_name": "ACME COMPANY",
            "name": "ACME COMPANY",
            "vat": VAT,
            "parent": None,
            "first_name": None,
            "last_name": None,
            "email": "contact@acme.be",
            "mobile": "+32 2 123 45 67",
            "birth_date": None,
            "number": "16/3",
            "street": "Rue de la Loi",
            "zip": "1000",
            "city": "Bruxelles",
            "country": {"id": "BE", "name": "Belgium"},
            "tags": None,
            "create_date": None,
            "update_date": None,
        }])

        [request] = self.requests
        # Compact: the dots and the prefix the client may type are not sent.
        self.assertEqual(request.url, f"https://cbeapi.be/api/v1/company/{VAT_DIGITS}")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")

    def test_by_vat_accepts_the_formatted_number(self):
        self.respond = lambda request: httpx.Response(200, json={"data": company()})

        response = self.get("/api/v1/contacts/company/vat/BE0123.456.749/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.requests[0].url.path, f"/api/v1/company/{VAT_DIGITS}")

    def test_by_vat_not_found(self):
        response = self.get(self.url_vat)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_by_vat_deleted_company(self):
        self.respond = lambda request: httpx.Response(200, json={"data": company(status="deleted")})

        response = self.get(self.url_vat)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_by_vat_unknown_country(self):
        self.respond = lambda request: httpx.Response(200, json={"data": company(country_code="XX")})

        response = self.get(self.url_vat)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()[0]["country"])

    def test_by_vat_invalid(self):
        # Wrong check digits, and not Belgian: refused before the register is called.
        for vat in ["BE0123456789", "FR40303265045", "nope"]:
            with self.subTest(vat=vat):
                response = self.get(f"/api/v1/contacts/company/vat/{vat}/")

                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.requests, [])

    # ------------------------------------------
    # By Name
    # ------------------------------------------

    def test_by_name(self):
        self.respond = lambda request: httpx.Response(200, json={"data": [
            company("ACME COMPANY"),
            company("ACME TRADE", cbe_number_formatted="0987.654.321"),
            company("ACME GONE", status="deleted"),
        ]})

        response = self.get(self.url_name, search="acme")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(item["name"], item["vat"]) for item in response.json()],
            [("ACME COMPANY", VAT), ("ACME TRADE", "BE0987654321")],
        )
        [request] = self.requests
        self.assertEqual(request.url.path, "/api/v1/company/search")
        self.assertEqual(dict(request.url.params), {"name": "acme"})

    def test_by_name_paginated_response(self):
        # The register may wrap the results with `links` and `meta`: only the
        # first page is read.
        self.respond = lambda request: httpx.Response(200, json={
            "data": [company()],
            "links": {"first": None, "last": None, "prev": None, "next": "https://cbeapi.be/api/v1/company/search?page=2"},
            "meta": {"current_page": 1, "last_page": 2, "per_page": 1, "total": 2},
        })

        response = self.get(self.url_name, search="acme")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(len(self.requests), 1)

    def test_by_name_no_result(self):
        self.respond = lambda request: httpx.Response(200, json={"data": []})

        response = self.get(self.url_name, search="nothing")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_by_name_search_required(self):
        for params in [{}, {"search": "a"}]:
            with self.subTest(params=params):
                response = self.get(self.url_name, **params)

                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.requests, [])

    # ------------------------------------------
    # Register Unavailable
    # ------------------------------------------

    @override_settings(VAT_CBEAPI_KEY=None)
    def test_not_set_up(self):
        for url, params in [(self.url_vat, {}), (self.url_name, {"search": "acme"})]:
            with self.subTest(url=url):
                response = self.get(url, **params)

                self.assertEqual(response.status_code, 503)
        self.assertEqual(self.requests, [])

    def test_register_error(self):
        responses = {
            "server error": lambda request: httpx.Response(500, text="Internal Server Error"),
            "bad key": lambda request: httpx.Response(401, json={"message": "Unauthenticated."}),
            "not json": lambda request: httpx.Response(200, text="<html></html>"),
        }
        for name, respond in responses.items():
            with self.subTest(name):
                self.respond = respond

                response = self.get(self.url_name, search="acme")

                self.assertEqual(response.status_code, 502)
                # Nothing of what the register said reaches the client.
                self.assertEqual(response.json(), {"detail": "The company register is unreachable."})

    def test_register_timeout(self):
        def respond(request):
            raise httpx.ConnectTimeout("timed out", request=request)
        self.respond = respond

        response = self.get(self.url_vat)

        self.assertEqual(response.status_code, 502)

    # ------------------------------------------
    # Access
    # ------------------------------------------

    def test_requires_the_create_scope(self):
        # On the token, not on the role: no model service is involved to check
        # the role, the scope frozen into the token at login is the whole check.
        self.user_access_token_frodon.scope = "totem.contact.read"

        for url, params in [(self.url_vat, {}), (self.url_name, {"search": "acme"})]:
            with self.subTest(url=url):
                response = self.get(url, **params)

                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json(), PERMISSION_DENIED)
        self.assertEqual(self.requests, [])

    def test_api_key_with_the_create_scope(self):
        self.api_key.scope = ["totem.contact.create"]
        self.api_key.save()
        self.respond = lambda request: httpx.Response(200, json={"data": company()})

        response = self.do_api_key_request(self.url_vat, "GET", self.api_key_secret)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_without_credentials(self):
        response = Client().get(self.url_vat)

        self.assertEqual(response.status_code, 401)
