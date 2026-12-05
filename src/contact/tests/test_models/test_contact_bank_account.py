from django.db import IntegrityError, transaction
from django.test import TestCase
from parameterized import parameterized

from contact.models import ContactBankAccount

from contact.tests.test_services.common_contact import CONTACT_BILBON_ID
from contact.tests.test_services.common_contact_bank_account import (
    ACCOUNT_SAM_BE_ID,
    IBAN_SAM_FR,
    ContactBankAccountServiceCommonMixin,
)

IBAN_BILBON = "GB29NWBK60161331926819"


class ContactBankAccountModelTest(ContactBankAccountServiceCommonMixin, TestCase):
    """ What `ContactBankAccount` holds on every write path: the electronic form
    of the IBAN and of the BIC, and one account per IBAN and contact. """

    def test_compacted_on_bulk_create(self):
        [account] = ContactBankAccount.objects.bulk_create([
            ContactBankAccount(contact_id=CONTACT_BILBON_ID, iban="gb29 nwbk 6016 1331 9268 19", bic="nwbk gb 2l"),
        ])

        account = ContactBankAccount.objects.get(pk=account.pk)
        self.assertEqual((account.iban, account.bic), (IBAN_BILBON, "NWBKGB2L"))

    @parameterized.expand(
        [
            ("as printed", {"iban": "gb29 nwbk 6016 1331 9268 19", "bic": "nwbk gb 2l"}, IBAN_BILBON, "NWBKGB2L"),
            ("a blank bic", {"bic": " "}, "BE71096123456769", None),
        ]
    )
    def test_compacted_on_update(self, label, values, iban, bic):
        ContactBankAccount.objects.filter(pk=ACCOUNT_SAM_BE_ID).update(**values)

        account = ContactBankAccount.objects.get(pk=ACCOUNT_SAM_BE_ID)
        self.assertEqual((account.iban, account.bic), (iban, bic))

    def test_compacted_on_save(self):
        account = ContactBankAccount(contact_id=CONTACT_BILBON_ID, iban="gb29 nwbk 6016 1331 9268 19", bic="nwbk gb 2l")
        account.save()

        account = ContactBankAccount.objects.get(pk=account.pk)
        self.assertEqual((account.iban, account.bic), (IBAN_BILBON, "NWBKGB2L"))

    @parameterized.expand(
        [
            # The QuerySet compacts, but cannot make a well-formed identifier of
            # what is not one: the format constraints hold the line.
            ("a malformed iban", {"iban": "GB29-NWBK!"}),
            ("a malformed bic", {"bic": "GEBA*EBB"}),
            ("an iban the contact already holds", {"iban": IBAN_SAM_FR}),
        ]
    )
    def test_constraints(self, label, values):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ContactBankAccount.objects.filter(pk=ACCOUNT_SAM_BE_ID).update(**values)
