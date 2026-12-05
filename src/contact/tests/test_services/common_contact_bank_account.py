from contact.models import ContactBankAccount

from contact.tests.test_services.common_contact import (
    CONTACT_ARAGORN_ID,
    CONTACT_SAM_ID,
    ContactServiceCommonMixin,
)

ACCOUNT_SAM_BE_ID = "01JC0000000000000000000001"
ACCOUNT_SAM_FR_ID = "01JC0000000000000000000002"
ACCOUNT_ARAGORN_ID = "01JC0000000000000000000003"

ACCOUNT_UNKNOWN_ID = "01JC0000000000000000000099"

IBAN_SAM_BE = "BE71096123456769"
IBAN_SAM_FR = "FR7630006000011234567890189"
IBAN_ARAGORN = "DE89370400440532013000"


class ContactBankAccountServiceCommonMixin(ContactServiceCommonMixin):
    """ The bank accounts, on top of the address book:

        Sam Gamegie      BE71096123456769             GEBABEBB     sequence 1
                         FR7630006000011234567890189  no BIC       sequence 2
        Aragorn Elessar  DE89370400440532013000       DEUTDEFF500  sequence 10

    Data only.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        ContactBankAccount.objects.bulk_create([
            ContactBankAccount(id=ACCOUNT_SAM_BE_ID, contact_id=CONTACT_SAM_ID, sequence=1, iban=IBAN_SAM_BE, bic="GEBABEBB"),
            ContactBankAccount(id=ACCOUNT_SAM_FR_ID, contact_id=CONTACT_SAM_ID, sequence=2, iban=IBAN_SAM_FR),
            ContactBankAccount(id=ACCOUNT_ARAGORN_ID, contact_id=CONTACT_ARAGORN_ID, iban=IBAN_ARAGORN, bic="DEUTDEFF500"),
        ])
