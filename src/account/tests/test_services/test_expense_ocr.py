from datetime import date
from decimal import Decimal
from unittest import mock

from asgiref.sync import async_to_sync
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from freezegun import freeze_time

from account.models import Expense
from account.services import ExpenseService, OcrNotSetUp, OcrProviderError
from base.models import Country
from contact.models import Contact
from core.services.exceptions import ServiceValidationMultiError
from core.testing import MediaRootTestMixin, ServiceTestCaseMixin

from account.tests.test_services.common_account import ACCOUNT_BREE_ID, ACCOUNT_SHIRE_ID, ACCOUNT_UNKNOWN_ID
from account.tests.test_services.common_account_category import CATEGORY_BREE_ID, CATEGORY_SHIRE_ID
from account.tests.test_services.common_account_movement import NOW
from account.tests.test_services.common_expense import ExpenseServiceCommonMixin

CONTACT_DRAGON_ID = "01JK0000000000000000000003"


def veryfi_response(**overrides):
    """ A Veryfi answer for a receipt of The Green Dragon, plain values. """
    response = {
        "id": 933760836,
        "document_type": "receipt",
        "date": "2026-10-10 13:10:00",
        "due_date": None,
        "invoice_number": "GD-42",
        "currency_code": "EUR",
        "subtotal": 20.0,
        "tax": 4.2,
        "tip": 2.0,
        "total": 26.2,
        "ocr_text": "THE GREEN DRAGON\nAle x4 ...",
        "vendor": {
            "name": "The Green Dragon",
            "vat_number": "BE 0123.456.789",
            "parsed_address": {
                "house_number": "1", "road": "Bywater Road", "postcode": "1000", "city": "Bywater",
                "country_alpha_2": "BE",
            },
        },
    }
    response.update(overrides)
    return response


def pdf(name="receipt.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 a receipt", content_type="application/pdf")


@freeze_time(NOW)
class ExpenseOcrServiceTest(ExpenseServiceCommonMixin, MediaRootTestMixin, ServiceTestCaseMixin, TestCase):
    """ `ExpenseService.upload`: scanned files read by the OCR provider become
    draft expenses, all or nothing.

    The provider is never called: `_ocr_veryfi_client` and
    `_ocr_veryfi_do_request` are patched, the latter answering recorded
    responses. No network, no bill -- and no Veryfi SDK needed to run them.

    One company in the contacts, The Green Dragon (BE0123456789), next to the
    two persons of the ledger; one country, Belgium.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Country.objects.create(code="BE", name="Belgium")
        cls.contact_dragon = Contact.objects.create(
            id=CONTACT_DRAGON_ID, is_company=True, name="The Green Dragon", vat="BE0123456789"
        )

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ExpenseService, user=self.user_frodon)
        patcher = mock.patch.object(ExpenseService, "_ocr_veryfi_client", new=mock.AsyncMock(return_value="client"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def upload(self, files, responses, defaults=None):
        """ `upload`, each file answered by the response at its position; an
        exception in `responses` is raised by that call. """
        by_name = {upload.name: response for upload, response in zip(files, responses)}

        def do_request(_self, client, upload):
            response = by_name[upload.name]
            if isinstance(response, Exception):
                raise response
            return response

        with mock.patch.object(ExpenseService, "_ocr_veryfi_do_request", autospec=True, side_effect=do_request) as m:
            self.do_request = m
            return async_to_sync(self.service.upload)(files, defaults or {})

    # ------------------------------------------
    # Normalisation
    # ------------------------------------------

    def test_postprocess_plain_and_wrapped(self):
        plain = ExpenseService._ocr_veryfi_postprocess_response(veryfi_response())
        wrapped = ExpenseService._ocr_veryfi_postprocess_response(veryfi_response(
            total={"value": 26.2, "score": 0.98},
            date={"value": "2026-10-10T13:10:00", "score": 0.9},
            vendor={"name": {"value": "The Green Dragon", "score": 0.9}, "vat_number": {"value": "BE0123456789"}},
        ))

        self.assertEqual(
            (plain["type"], plain["date"], plain["reference"], plain["amount_total"], plain["amount_tax"]),
            ("receipt", date(2026, 10, 10), "GD-42", Decimal("26.20"), Decimal("4.20")),
        )
        self.assertEqual(plain["vendor"]["city"], "Bywater")
        self.assertEqual(plain["raw_text"], "THE GREEN DRAGON\nAle x4 ...")
        self.assertEqual(
            (wrapped["date"], wrapped["amount_total"], wrapped["vendor"]["name"]),
            (date(2026, 10, 10), Decimal("26.20"), "The Green Dragon"),
        )

    def test_postprocess_unreadable(self):
        extracted = ExpenseService._ocr_veryfi_postprocess_response(
            {"document_type": "purchase_order", "date": "soon", "total": "n/a", "vendor": None}
        )

        self.assertEqual(
            (extracted["type"], extracted["date"], extracted["amount_total"], extracted["vendor"]["name"]),
            (None, None, None, None),
        )

    # ------------------------------------------
    # Upload
    # ------------------------------------------

    def test_upload(self):
        [expense] = self.upload(
            [pdf()], [veryfi_response()], defaults={"type": "invoice", "account": ACCOUNT_SHIRE_ID}
        )

        expense = Expense.objects.get(pk=expense.pk)
        self.assertEqual(
            (expense.status, expense.type, expense.name, expense.reference, expense.date),
            ("draft", "receipt", "The Green Dragon", "GD-42", date(2026, 10, 10)),
        )
        # The total read, tip included: the subtotal is what remains once the tax is off.
        self.assertEqual(
            (expense.amount_subtotal, expense.amount_tax, expense.amount_total),
            (Decimal("22.00"), Decimal("4.20"), Decimal("26.20")),
        )
        self.assertEqual((expense.account_id, expense.contact_id), (ACCOUNT_SHIRE_ID, CONTACT_DRAGON_ID))
        self.assertEqual(expense.number, "EXP/2026/00003")
        self.assertEqual((expense.file_mimetype, expense.ocr_provider), ("application/pdf", "veryfi"))
        self.assertEqual(expense.ocr_raw_text, "THE GREEN DRAGON\nAle x4 ...")
        self.assertEqual(expense.ocr_data["id"], 933760836)
        # Rewound after the copy sent to the provider: stored whole.
        with open(expense.file_content.storage.symlink_path(expense.file_content.name), "rb") as stored:
            self.assertEqual(stored.read(), b"%PDF-1.4 a receipt")

    def test_upload_defaults_fill_the_gaps(self):
        [expense] = self.upload(
            [pdf()], [veryfi_response(document_type=None, invoice_number=None)],
            defaults={"type": "invoice", "account": ACCOUNT_BREE_ID, "category": CATEGORY_BREE_ID},
        )

        expense = Expense.objects.get(pk=expense.pk)
        self.assertEqual(
            (expense.type, expense.reference, expense.account_id, expense.category_id),
            ("invoice", None, ACCOUNT_BREE_ID, CATEGORY_BREE_ID),
        )

    def test_upload_contacts(self):
        # Matched by VAT despite another name, matched by name without a VAT, and an
        # unknown shop read twice: created once, as a company with its address.
        files = [pdf("a.pdf"), pdf("b.pdf"), pdf("c.pdf"), pdf("d.pdf")]
        responses = [
            veryfi_response(vendor={"name": "Green Dragon Inn", "vat_number": "be0123456789"}),
            veryfi_response(vendor={"name": "the green dragon"}),
            veryfi_response(vendor={
                "name": "The Ivy Bush", "parsed_address": {"road": "Bywater Road", "country_alpha_2": "BE"},
            }),
            veryfi_response(vendor={"name": "THE IVY BUSH"}),
        ]

        expenses = self.upload(files, responses)

        ivy = Contact.objects.get(name="The Ivy Bush")
        self.assertEqual((ivy.is_company, ivy.street, ivy.country_id, ivy.vat), (True, "Bywater Road", "BE", None))
        self.assertEqual(
            [expense.contact_id for expense in expenses],
            [CONTACT_DRAGON_ID, CONTACT_DRAGON_ID, ivy.pk, ivy.pk],
        )
        self.assertEqual(Contact.objects.filter(name__iexact="the ivy bush").count(), 1)

    def test_upload_without_supplier(self):
        [expense] = self.upload([pdf("scan 12.pdf")], [veryfi_response(vendor={})])

        self.assertEqual((expense.contact_id, expense.name), (None, "scan 12"))

    def test_upload_drops_what_a_draft_refuses(self):
        expenses = self.upload(
            [pdf("future.pdf"), pdf("currency.pdf"), pdf("zero.pdf")],
            [
                veryfi_response(date="2027-01-01", due_date="2026-12-01"),
                veryfi_response(currency_code="XYZ"),
                veryfi_response(total=0, tax=0),
            ],
        )

        future, currency, zero = (Expense.objects.get(pk=expense.pk) for expense in expenses)
        self.assertEqual((future.date, future.due_date), (None, date(2026, 12, 1)))
        # Amounts read in an unknown currency would read as euros: dropped with it.
        self.assertEqual(
            (currency.currency_code, currency.amount_subtotal, currency.amount_tax), ("EUR", None, Decimal("0"))
        )
        self.assertEqual((zero.amount_subtotal, zero.amount_total), (None, None))

    # ------------------------------------------
    # All or nothing
    # ------------------------------------------

    def test_upload_invalid_defaults(self):
        for defaults, key in [
            ({"account": ACCOUNT_UNKNOWN_ID}, "account"),
            ({"account": ACCOUNT_BREE_ID, "category": CATEGORY_SHIRE_ID}, "category"),
            ({"type": "bill"}, "type"),
        ]:
            with self.subTest(key=key):
                with self.assertRaises(ServiceValidationMultiError) as context:
                    self.upload([pdf()], [veryfi_response()], defaults=defaults)

                self.assertEqual(context.exception.code, "ocr_invalid_defaults")
                self.assertIn(key, context.exception.dict()[0])
                self.do_request.assert_not_called()

    def test_upload_invalid_files(self):
        with self.assertRaises(ServiceValidationMultiError) as context:
            self.upload(
                [pdf("a.pdf"), SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")],
                [veryfi_response(), veryfi_response()],
            )

        self.assertEqual(context.exception.code, "ocr_invalid_files")
        self.assertEqual(list(context.exception.dict()), [1])
        self.do_request.assert_not_called()

        with self.assertRaises(ServiceValidationMultiError):
            self.upload([], [])

    def test_upload_provider_failure(self):
        files = [pdf("a.pdf"), pdf("b.pdf"), pdf("c.pdf")]
        responses = [
            veryfi_response(vendor={"name": "The Ivy Bush"}),
            OcrProviderError("Rate limit exceeded"),
            veryfi_response(),
        ]

        with self.assertRaises(OcrProviderError) as context:
            self.upload(files, responses)

        self.assertEqual(context.exception.indexes, [1])
        # Every file was tried, and nothing was kept.
        self.assertEqual(self.do_request.call_count, 3)
        self.assertEqual(Expense.objects.count(), 2)
        self.assertFalse(Contact.objects.filter(name="The Ivy Bush").exists())

    def test_upload_refused_expense_rolls_the_supplier_back(self):
        # A new supplier, then an expense the creation refuses: neither is kept.
        with mock.patch.object(ExpenseService, "_ocr_sanitize_values", autospec=True, side_effect=lambda s, v: {
            **v, "amount_subtotal": Decimal("-5"), "amount_tax": Decimal("0"),
        }):
            with self.assertRaises(ServiceValidationMultiError):
                self.upload([pdf()], [veryfi_response(vendor={"name": "The Ivy Bush"})])

        self.assertEqual(Expense.objects.count(), 2)
        self.assertFalse(Contact.objects.filter(name="The Ivy Bush").exists())


class ExpenseOcrSetUpTest(ExpenseServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ Without its configuration parameters, the upload is off. """

    def test_not_set_up(self):
        service = self.get_service(ExpenseService, user=self.user_frodon)

        with self.assertRaises(OcrNotSetUp):
            async_to_sync(service.upload)([pdf()], {})
