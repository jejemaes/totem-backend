from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from contact.models import ContactBankAccount
from contact.services import ContactBankAccountService
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin

from contact.tests.test_services.common_contact import CONTACT_SAM_ID
from contact.tests.test_services.common_contact_bank_account import (
    ACCOUNT_ARAGORN_ID,
    ACCOUNT_SAM_BE_ID,
    ACCOUNT_SAM_FR_ID,
    ACCOUNT_UNKNOWN_ID,
    ContactBankAccountServiceCommonMixin,
)

# As the common data leaves them.
SEQUENCES = {ACCOUNT_SAM_BE_ID: 1, ACCOUNT_SAM_FR_ID: 2, ACCOUNT_ARAGORN_ID: 10}


class ContactBankAccountResequenceServiceTest(ContactBankAccountServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ No access rules tests: no `BaseRule` is registered for `ContactBankAccount`. """

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ContactBankAccountService, user=self.user_frodon)

    # ------------------------------------------
    # Resequence
    # ------------------------------------------

    @parameterized.expand(
        [
            ("the accounts of a contact", [ACCOUNT_SAM_FR_ID, ACCOUNT_SAM_BE_ID], None, 0, {ACCOUNT_SAM_FR_ID: 1, ACCOUNT_SAM_BE_ID: 2}),
            # Only the records given are numbered.
            ("a partial list", [ACCOUNT_ARAGORN_ID], None, 0, {ACCOUNT_ARAGORN_ID: 1}),
            ("with an offset", [ACCOUNT_SAM_FR_ID, ACCOUNT_SAM_BE_ID], None, 20, {ACCOUNT_SAM_FR_ID: 21, ACCOUNT_SAM_BE_ID: 22}),
            ("within the filters", [ACCOUNT_SAM_FR_ID, ACCOUNT_SAM_BE_ID], {"contact_id": CONTACT_SAM_ID}, 0, {ACCOUNT_SAM_FR_ID: 1, ACCOUNT_SAM_BE_ID: 2}),
            ("no pk", [], None, 0, {}),
        ]
    )
    def test_resequence(self, label, pks, filters, offset, expected):
        count = async_to_sync(self.service.resequence)(pks, filters=filters, offset=offset)

        self.assertEqual(count, len(pks))
        self.assertEqual(dict(ContactBankAccount.objects.values_list("pk", "sequence")), {**SEQUENCES, **expected})

    @parameterized.expand(
        [
            # All or nothing, keyed on `ids`.
            ("a repeated pk", [ACCOUNT_SAM_BE_ID, ACCOUNT_SAM_BE_ID], None),
            ("an unknown pk", [ACCOUNT_SAM_BE_ID, ACCOUNT_UNKNOWN_ID], None),
            # Another contact's account, through the filters a nested route sets.
            ("outside the filters", [ACCOUNT_SAM_BE_ID, ACCOUNT_ARAGORN_ID], {"contact_id": CONTACT_SAM_ID}),
        ]
    )
    def test_resequence_invalid(self, label, pks, filters):
        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.resequence)(pks, filters=filters)

        self.assertEqual(list(ctx.exception.dict()), ["ids"])
        self.assertEqual(dict(ContactBankAccount.objects.values_list("pk", "sequence")), SEQUENCES)
