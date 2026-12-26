from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.client import MULTIPART_CONTENT
from freezegun import freeze_time
from parameterized import parameterized

from account.models import Expense
from authentication.testing import mint_access_token
from core.testing import APITestCaseMixin, MediaRootTestMixin
from document.tests.images import pdf_bytes
from user.access_rights import get_user_scopes

from .common import (
    ACCOUNT_ID1,
    ACCOUNT_ID2,
    CATEGORY_BREE_ID,
    CATEGORY_SHIRE_ID,
    CONTACT_TOBOLD_ID,
    EXPENSE_SCOPES,
    MOVEMENT_SCOPES,
    PERMISSION_DENIED,
    CommonTestMixin,
)

EXPENSE_ID1 = "01JV0000000000000000000001"
EXPENSE_ID2 = "01JV0000000000000000000002"

EXPENSE_FIELDS = [
    "id", "number", "status", "name", "reference", "date", "due_date", "contact", "account", "category", "description",
    "type", "amount_subtotal", "amount_tax", "amount_total", "currency_code", "file_content", "file_mimetype",
    "ocr_provider", "ocr_raw_text", "amount_paid",
    "amount_residual", "payment_status", "create_date", "update_date",
]


@freeze_time("2026-10-20 10:00:00")
class ExpenseAPITest(CommonTestMixin, MediaRootTestMixin, APITestCaseMixin, TestCase):
    """ `/accounting/expenses/`: the multipart creation, the list and its filters,
    what the status of an expense lets change and delete, the scopes. The
    payments of an expense are tested in `test_expense_payments`, its status
    changes in `test_expense_actions`.

    EXPENSE_ID1 is a draft, EXPENSE_ID2 done.

    No access rules tests: no `BaseRule` is registered for `Expense`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.expense_pipeweed, cls.expense_ale = Expense.objects.bulk_create([
            Expense(
                id=EXPENSE_ID1, name="Pipe-weed", reference="OLD-TOBY-7", date="2026-10-15", contact=cls.contact_tobold,
                account=cls.account_shire, category=cls.category_shire, amount_subtotal=Decimal("100.00"),
            ),
            Expense(
                id=EXPENSE_ID2, date="2026-09-01", status="done", contact=cls.contact_lobelia,
                account=cls.account_bree, amount_subtotal=Decimal("40.00"), currency_code="USD",
            ),
        ])
        Expense.objects.refresh_computed()
        cls.role.permissions = EXPENSE_SCOPES
        cls.role.rules = []
        cls.role.save()
        cls.url = "/api/v1/accounting/expenses/"
        cls.url_detail = f"/api/v1/accounting/expenses/{EXPENSE_ID1}/"

    payload_create = {
        "date": "2026-10-18",
        "contact": CONTACT_TOBOLD_ID,
        "account": ACCOUNT_ID1,
        "type": "receipt",
        "amount_subtotal": "20.00",
        "amount_tax": "5.00",
        "reference": "OLD-TOBY-8",
        "name": "More pipe-weed",
        "category": CATEGORY_SHIRE_ID,
    }

    # ------------------------------------------
    # List
    # ------------------------------------------

    def test_list_response(self):
        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        # Newest first.
        self.assertEqual([item["id"] for item in results], [EXPENSE_ID1, EXPENSE_ID2])
        # Read back: the bulk-created instance holds no paid amounts.
        self.assert_api_format(results[0], Expense.objects.get(pk=EXPENSE_ID1))

    @parameterized.expand(
        [
            ("not paid", {"payment_status": "not_paid"}, [EXPENSE_ID1, EXPENSE_ID2]),
            ("draft", {"status": "draft"}, [EXPENSE_ID1]),
            ("receipt", {"type": "receipt"}, []),
            ("invoice", {"type": "invoice"}, [EXPENSE_ID1, EXPENSE_ID2]),
            ("draft or done", {"status": "draft,done"}, [EXPENSE_ID1, EXPENSE_ID2]),
            ("by id", {"id": EXPENSE_ID2}, [EXPENSE_ID2]),
            ("by several ids", {"id": f"{EXPENSE_ID1},{EXPENSE_ID2}"}, [EXPENSE_ID1, EXPENSE_ID2]),
            ("paid", {"payment_status": "paid"}, []),
            ("account", {"account": ACCOUNT_ID1}, [EXPENSE_ID1]),
            ("category", {"category": CATEGORY_SHIRE_ID}, [EXPENSE_ID1]),
            ("no category", {"category": "null"}, [EXPENSE_ID2]),
            ("from", {"date_from": "2026-10-01"}, [EXPENSE_ID1]),
            ("search the number", {"search": "00002"}, [EXPENSE_ID2]),
            ("search the reference", {"search": "toby"}, [EXPENSE_ID1]),
            ("search the name", {"search": "weed"}, [EXPENSE_ID1]),
        ]
    )
    def test_list_filters(self, label, params, expected_pks):
        response = self.do_request("GET", self.url, params=params)

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()["results"]], expected_pks)

    @parameterized.expand(
        [
            ("no scope", [], 403),
            ("read", ["totem.expense.read"], 200),
            ("the other scopes", ["totem.expense.create", "totem.expense.update", "totem.expense.delete"], 403),
            ("another resource", MOVEMENT_SCOPES, 403),
        ]
    )
    def test_list_user_access_rights(self, label, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("GET", self.url)

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Create
    # ------------------------------------------

    def test_create_incomplete_response(self):
        # A draft needs nothing: `confirm` requires what it does.
        response = self.do_request("POST", self.url, data={"name": "A scanned receipt"}, content_type=MULTIPART_CONTENT)

        self.assertEqual(response.status_code, 201, response.json())
        expense = Expense.objects.get(pk=response.json()["id"])
        self.assertEqual((expense.status, expense.contact_id, expense.amount_total), ("draft", None, None))
        self.assertEqual(
            {
                name: response.json()[name]
                for name in ("date", "contact", "account", "category", "amount_subtotal", "amount_total")
            },
            {
                "date": None, "contact": None, "account": None, "category": None, "amount_subtotal": None,
                "amount_total": None,
            },
        )
        self.assertEqual(set(EXPENSE_FIELDS), set(response.json()))

    def test_create_response(self):
        upload = SimpleUploadedFile("bill.pdf", pdf_bytes(), content_type="application/pdf")
        response = self.do_request(
            "POST", self.url, data={**self.payload_create, "file_content": upload}, content_type=MULTIPART_CONTENT
        )

        self.assertEqual(response.status_code, 201, response.json())
        expense = Expense.objects.get(pk=response.json()["id"])
        self.assertEqual(expense.number, "EXP/2026/00003")
        self.assertEqual(expense.file_mimetype, "application/pdf")
        self.assertTrue(expense.file_content.name.startswith(f"account.expense/file_content/{expense.pk}/"))
        self.assert_api_format(response.json(), expense)

    @parameterized.expand(
        [
            ("a text file", {"file_content": SimpleUploadedFile("bill.txt", b"owed")}, ["file", "file_content"]),
            ("a negative total", {"amount_subtotal": "-6"}, ["form", "amount_subtotal"]),
            ("an unknown type", {"type": "bill"}, ["form", "type"]),
            ("an unknown contact", {"contact": "01JK0000000000000000000099"}, ["form", "contact"]),
            # The expense is on SHIRE.
            ("a category of another account", {"category": CATEGORY_BREE_ID}, ["form", "category"]),
        ]
    )
    def test_create_request_field_validation(self, label, extra, loc):
        data = {**self.payload_create, **extra}
        response = self.do_request("POST", self.url, data=data, content_type=MULTIPART_CONTENT)

        self.assertEqual(response.status_code, 422, response.json())
        self.assertEqual([detail["loc"][0] for detail in response.json()["detail"]], [loc[0]])
        self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], [loc[-1]])
        self.assertEqual(Expense.objects.count(), 2)

    @parameterized.expand(
        [
            ("no scope", [], 403),
            ("create", ["totem.expense.create"], 201),
            ("the other scopes", ["totem.expense.read", "totem.expense.update", "totem.expense.delete"], 403),
        ]
    )
    def test_create_user_access_rights(self, label, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", self.url, data=self.payload_create, content_type=MULTIPART_CONTENT)

        self.assertEqual(response.status_code, status_code)

    # ------------------------------------------
    # Update
    # ------------------------------------------

    def test_update_response(self):
        response = self.do_request("PATCH", self.url_detail, data={"amount_subtotal": "70.00", "amount_tax": "10.00"})

        self.assertEqual(response.status_code, 200, response.json())
        expense = Expense.objects.get(pk=EXPENSE_ID1)
        self.assertEqual((expense.amount_total, expense.amount_residual), (Decimal("80.00"), Decimal("80.00")))
        self.assert_api_format(response.json(), expense)

    @parameterized.expand(
        [
            ("a category of another account", {"category": CATEGORY_BREE_ID}),
            # The category stays, the account changes under it.
            ("another account under its category", {"account": ACCOUNT_ID2}),
        ]
    )
    def test_update_request_field_validation(self, label, payload):
        response = self.do_request("PATCH", self.url_detail, data=payload)

        self.assertEqual(response.status_code, 422, response.json())
        self.assertEqual([detail["loc"][-1] for detail in response.json()["detail"]], ["category"])
        expense = Expense.objects.get(pk=EXPENSE_ID1)
        self.assertEqual((expense.account_id, expense.category_id), (ACCOUNT_ID1, CATEGORY_SHIRE_ID))

    @parameterized.expand(
        [
            ("a locked field", {"amount_subtotal": "30.00"}, 422),
            ("an editable one", {"reference": "ALE-2"}, 200),
        ]
    )
    def test_update_done(self, label, payload, status_code):
        response = self.do_request("PATCH", f"{self.url}{EXPENSE_ID2}/", data=payload)

        self.assertEqual(response.status_code, status_code, response.json())
        expense = Expense.objects.get(pk=EXPENSE_ID2)
        if status_code == 422:
            self.assertEqual(
                response.json()["detail"],
                [{
                    "type": "validation_error", "loc": ["body", "request_body", "amount_subtotal"],
                    "msg": "A done expense cannot change: reset it to draft first.", "ctx": {"key": EXPENSE_ID2},
                }],
            )
            self.assertEqual(expense.amount_total, Decimal("40.00"))
        else:
            self.assertEqual(expense.reference, "ALE-2")

    # ------------------------------------------
    # Delete
    # ------------------------------------------

    @parameterized.expand([("a draft", EXPENSE_ID1, 204), ("a done one", EXPENSE_ID2, 422)])
    def test_delete_response(self, label, pk, status_code):
        response = self.do_request("DELETE", f"{self.url}{pk}/")

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(Expense.objects.filter(pk=pk).exists(), status_code == 422)

    # ------------------------------------------
    # Utils
    # ------------------------------------------

    def do_request(self, method, url, auth="user", data=None, params=None, content_type=None):
        extra = {"content_type": content_type} if content_type else {}
        if auth == "apikey":
            return self.do_api_key_request(url, method, self.api_key_secret, data=data, params=params or {}, **extra)
        token = mint_access_token(self.user_frodon, get_user_scopes(self.user_frodon))
        return self.do_api_request(url, method, token, data=data, params=params or {}, **extra)

    def assert_api_format(self, api_data, obj, fields=None):
        fields = fields or EXPENSE_FIELDS

        for name in (
            "id", "number", "status", "type", "name", "reference", "description", "currency_code", "file_mimetype",
            "payment_status", "ocr_provider", "ocr_raw_text",
        ):
            self.assertEqual(api_data[name], getattr(obj, name))
        for name in ("amount_subtotal", "amount_tax", "amount_total", "amount_paid", "amount_residual"):
            self.assertEqual(Decimal(api_data[name]), getattr(obj, name))
        self.assertEqual(api_data["date"], obj.date.isoformat())
        self.assertEqual(api_data["contact"]["id"], obj.contact_id)
        self.assertEqual(api_data["account"]["id"], obj.account_id)
        self.assertEqual(api_data["category"]["id"] if api_data["category"] else None, obj.category_id)
        if obj.file_content:
            self.assertEqual(
                api_data["file_content"].split("?")[0],
                obj.file_content.storage.url(obj.file_content.name).split("?")[0],
            )
        else:
            self.assertIsNone(api_data["file_content"])
        self.assertEqual(set(fields), set(api_data))
