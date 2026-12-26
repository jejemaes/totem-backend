from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.client import MULTIPART_CONTENT
from freezegun import freeze_time
from parameterized import parameterized

from account.models import Expense
from account.services import ExpenseService, OcrProviderError
from authentication.testing import mint_access_token
from core.testing import APITestCaseMixin, MediaRootTestMixin
from user.access_rights import get_user_scopes

from .common import ACCOUNT_ID1, ACCOUNT_ID2, CATEGORY_SHIRE_ID, EXPENSE_SCOPES, CommonTestMixin


# Taken before any patch: `setUp` replaces it on the class.
REAL_VERYFI_CLIENT = ExpenseService._ocr_veryfi_client


def veryfi_response(name="The Green Dragon", **overrides):
    """ A Veryfi answer for a receipt, plain values. """
    response = {
        "id": 933760836,
        "document_type": "receipt",
        "date": "2026-10-10 13:10:00",
        "invoice_number": "GD-42",
        "currency_code": "EUR",
        "tax": 4.2,
        "total": 26.2,
        "ocr_text": "THE GREEN DRAGON",
        "vendor": {"name": name},
    }
    response.update(overrides)
    return response


def pdf(name):
    return SimpleUploadedFile(name, b"%PDF-1.4 a receipt", content_type="application/pdf")


@freeze_time("2026-10-20 10:00:00")
class ExpenseUploadAPITest(CommonTestMixin, MediaRootTestMixin, APITestCaseMixin, TestCase):
    """ `POST /accounting/expenses/upload/`: the multipart body, the response, where
    each error is located, the statuses of the provider, the scopes. What the
    service does with the files is tested in `test_services/test_expense_ocr`.

    The provider is never called: its client and its request are patched, the
    request answering by file name.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.role.permissions = EXPENSE_SCOPES
        cls.role.rules = []
        cls.role.save()
        cls.url = "/api/v1/accounting/expenses/upload/"

    def setUp(self):
        super().setUp()
        self.responses = {}

        def do_request(_self, client, upload):
            response = self.responses[upload.name]
            if isinstance(response, Exception):
                raise response
            return response

        for name, patch in [
            ("_ocr_veryfi_client", mock.patch.object(
                ExpenseService, "_ocr_veryfi_client", new=mock.AsyncMock(return_value="client")
            )),
            ("_ocr_veryfi_do_request", mock.patch.object(
                ExpenseService, "_ocr_veryfi_do_request", autospec=True, side_effect=do_request
            )),
        ]:
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)

    def post(self, files, **form):
        token = mint_access_token(self.user_frodon, get_user_scopes(self.user_frodon))
        return self.do_api_request(
            self.url, "POST", token, data={"files": files, **form}, params={}, content_type=MULTIPART_CONTENT
        )

    def test_upload(self):
        self.responses = {"a.pdf": veryfi_response(), "b.pdf": veryfi_response(name="The Ivy Bush")}

        response = self.post([pdf("a.pdf"), pdf("b.pdf")], account=ACCOUNT_ID1, category=CATEGORY_SHIRE_ID)

        self.assertEqual(response.status_code, 201, response.json())
        first, second = response.json()
        # In the order of the files.
        self.assertEqual((first["name"], second["name"]), ("The Green Dragon", "The Ivy Bush"))
        self.assertEqual(
            (first["status"], first["type"], first["amount_total"], first["account"]["id"], first["category"]["id"]),
            ("draft", "receipt", "26.20", ACCOUNT_ID1, CATEGORY_SHIRE_ID),
        )
        self.assertEqual((first["ocr_provider"], first["ocr_raw_text"]), ("veryfi", "THE GREEN DRAGON"))
        self.assertEqual(first["contact"]["display_name"], "The Green Dragon")
        self.assertNotIn("ocr_data", first)
        self.assertEqual(Expense.objects.count(), 2)

    def test_upload_invalid_default(self):
        self.responses = {"a.pdf": veryfi_response()}

        response = self.post([pdf("a.pdf")], account=ACCOUNT_ID2, category=CATEGORY_SHIRE_ID)

        self.assertEqual(response.status_code, 422, response.json())
        self.assertEqual([detail["loc"] for detail in response.json()["detail"]], [["form", "category"]])
        self._ocr_veryfi_do_request.assert_not_called()

    def test_upload_invalid_file(self):
        self.responses = {"a.pdf": veryfi_response(), "notes.txt": veryfi_response()}

        response = self.post([pdf("a.pdf"), SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")])

        self.assertEqual(response.status_code, 422, response.json())
        [detail] = response.json()["detail"]
        self.assertEqual((detail["loc"], detail["ctx"]["key"]), (["file", "files"], 1))
        self._ocr_veryfi_do_request.assert_not_called()

    def test_upload_provider_failure(self):
        self.responses = {"a.pdf": veryfi_response(), "b.pdf": OcrProviderError("The OCR service could not read b.pdf")}

        response = self.post([pdf("a.pdf"), pdf("b.pdf")])

        self.assertEqual(response.status_code, 502, response.json())
        self.assertEqual(Expense.objects.count(), 0)

    def test_upload_not_set_up(self):
        # The real client: no configuration parameter is stored.
        with mock.patch.object(ExpenseService, "_ocr_veryfi_client", REAL_VERYFI_CLIENT):
            response = self.post([pdf("a.pdf")])

        self.assertEqual(response.status_code, 503, response.json())

    @parameterized.expand(
        [
            ("no scope", [], 403),
            ("create", ["totem.expense.create"], 201),
            ("the other scopes", ["totem.expense.read", "totem.expense.update", "totem.expense.delete"], 403),
        ]
    )
    def test_upload_user_access_rights(self, label, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()
        self.responses = {"a.pdf": veryfi_response()}

        response = self.post([pdf("a.pdf")])

        self.assertEqual(response.status_code, status_code)
