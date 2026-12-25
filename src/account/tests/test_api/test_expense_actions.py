from decimal import Decimal

from django.test import TestCase
from freezegun import freeze_time
from parameterized import parameterized

from account.models import AccountMovement, Expense
from authentication.testing import mint_access_token
from core.testing import APITestCaseMixin
from user.access_rights import get_user_scopes

from .common import ACCOUNT_ID1, EXPENSE_SCOPES, MOVEMENT_SCOPES, PERMISSION_DENIED, CommonTestMixin

EXPENSE_DRAFT_ID = "01JV0000000000000000000001"
EXPENSE_DONE_ID = "01JV0000000000000000000002"
EXPENSE_SCAN_ID = "01JV0000000000000000000003"

# The actions, the status each one reaches from the one it changes, and the
# expense it is tried on.
ACTIONS = [
    ("confirm", EXPENSE_DRAFT_ID, "done"),
    ("reset", EXPENSE_DONE_ID, "draft"),
    ("cancel", EXPENSE_DRAFT_ID, "cancelled"),
]


@freeze_time("2026-10-20 10:00:00")
class ExpenseActionsAPITest(CommonTestMixin, APITestCaseMixin, TestCase):
    """ `/accounting/expenses/confirm/`, `/reset/` and `/cancel/`: the body, the
    response, the scopes. What each status change does -- the movement, the
    payments holding it back, all or nothing -- is tested on the service
    (`test_expense_status`).

        EXPENSE_DRAFT_ID  draft, complete      SHIRE  25.00
        EXPENSE_DONE_ID   done, its movement   SHIRE  40.00
        EXPENSE_SCAN_ID   draft, nothing filled

    No access rules tests: no `BaseRule` is registered for `Expense`.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        _draft, done, _scan = Expense.objects.bulk_create([
            Expense(
                id=EXPENSE_DRAFT_ID, name="Mushrooms", date="2026-10-15", contact=cls.contact_tobold,
                account=cls.account_shire, amount_subtotal=Decimal("25.00"),
            ),
            Expense(
                id=EXPENSE_DONE_ID, name="Ale", date="2026-10-15", status="done", contact=cls.contact_lobelia,
                account=cls.account_shire, amount_subtotal=Decimal("40.00"),
            ),
            Expense(id=EXPENSE_SCAN_ID),
        ])
        # As `ExpenseService.confirm` books it.
        AccountMovement.objects.create(
            name="EXP/2026/00002 - Ale", amount=Decimal("-40.00"), date="2026-10-15", account=cls.account_shire,
            reference=done.number, origin_type="expense", expense=done,
        )
        cls.role.permissions = ["totem.expense.update"]
        cls.role.rules = []
        cls.role.save()
        cls.url = "/api/v1/accounting/expenses/"

    # ------------------------------------------
    # Response
    # ------------------------------------------

    @parameterized.expand(ACTIONS)
    def test_response(self, action, pk, status):
        response = self.do_request("POST", f"{self.url}{action}/", data={"id": pk})

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(Expense.objects.get(pk=pk).status, status)
        # The movement follows: booked by the confirm, deleted by the other two.
        self.assertEqual(
            AccountMovement.objects.filter(expense_id=pk).exists(), status == "done"
        )

    # ------------------------------------------
    # Request
    # ------------------------------------------

    @parameterized.expand(
        [
            ("ids, as a string", {"id": f"{EXPENSE_DRAFT_ID},{EXPENSE_SCAN_ID}"}, 204, [EXPENSE_DRAFT_ID, EXPENSE_SCAN_ID]),
            ("ids, as a list", {"id": [EXPENSE_DRAFT_ID, EXPENSE_SCAN_ID]}, 204, [EXPENSE_DRAFT_ID, EXPENSE_SCAN_ID]),
            ("other filters", {"status": "draft", "account": ACCOUNT_ID1}, 204, [EXPENSE_DRAFT_ID]),
            ("matching nothing", {"date_from": "2027-01-01"}, 204, []),
            ("no filter", {}, 422, []),
            ("an invalid filter", {"date_from": "not a date"}, 422, []),
            # Refused rather than matching nothing, which would answer 204 having done nothing.
            ("a malformed id", {"id": "not-a-ulid"}, 422, []),
        ]
    )
    def test_cancel_request(self, label, data, status_code, cancelled_pks):
        response = self.do_request("POST", f"{self.url}cancel/", data=data)

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(
            sorted(Expense.objects.filter(status="cancelled").values_list("pk", flat=True)), cancelled_pks
        )

    def test_confirm_request_refused(self):
        # One refused: none confirmed, each error keyed by the expense in `ctx`.
        response = self.do_request("POST", f"{self.url}confirm/", data={"id": f"{EXPENSE_DONE_ID},{EXPENSE_SCAN_ID}"})

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            sorted((detail["ctx"]["key"], detail["loc"][-1]) for detail in response.json()["detail"]),
            [
                (EXPENSE_DONE_ID, "__all__"),
                (EXPENSE_SCAN_ID, "account"),
                (EXPENSE_SCAN_ID, "amount_subtotal"),
                (EXPENSE_SCAN_ID, "contact"),
                (EXPENSE_SCAN_ID, "date"),
                (EXPENSE_SCAN_ID, "name"),
            ],
        )
        self.assertEqual(response.json()["detail"][0]["loc"][:2], ["body", "filters"])
        self.assertEqual(Expense.objects.get(pk=EXPENSE_SCAN_ID).status, "draft")

    # ------------------------------------------
    # Access rights
    # ------------------------------------------

    @parameterized.expand(
        [
            (f"{action}, {label}", action, pk, permissions, status_code)
            for action, pk, _status in ACTIONS
            for label, permissions, status_code in [
                ("no scope", [], 403),
                ("update", ["totem.expense.update"], 204),
                ("the other scopes", [s for s in EXPENSE_SCOPES if s != "totem.expense.update"], 403),
                ("another resource", MOVEMENT_SCOPES, 403),
            ]
        ]
    )
    def test_user_access_rights(self, label, action, pk, permissions, status_code):
        self.role.permissions = permissions
        self.role.save()

        response = self.do_request("POST", f"{self.url}{action}/", data={"id": pk})

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    @parameterized.expand(
        [
            (f"{action}, {label}", action, pk, permissions, status_code)
            for action, pk, _status in ACTIONS
            for label, permissions, status_code in [
                ("no scope", [], 403),
                ("update", ["totem.expense.update"], 204),
                ("the other scopes", [s for s in EXPENSE_SCOPES if s != "totem.expense.update"], 403),
                ("another resource", MOVEMENT_SCOPES, 403),
            ]
        ]
    )
    def test_apikey_access_rights(self, label, action, pk, permissions, status_code):
        self.api_key.scope = permissions
        self.api_key.save()

        response = self.do_request("POST", f"{self.url}{action}/", auth="apikey", data={"id": pk})

        self.assertEqual(response.status_code, status_code)
        if status_code == 403:
            self.assertEqual(response.json(), PERMISSION_DENIED)

    # ------------------------------------------
    # Utils
    # ------------------------------------------

    def do_request(self, method, url, auth="user", data=None, params=None):
        if auth == "apikey":
            return self.do_api_key_request(url, method, self.api_key_secret, data=data, params=params or {})
        token = mint_access_token(self.user_frodon, get_user_scopes(self.user_frodon))
        return self.do_api_request(url, method, token, data=data, params=params or {})
