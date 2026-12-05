from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from contact.models import Contact, ContactBankAccount
from contact.schemas import (
    ContactBankAccountCreateSchema,
    ContactBankAccountFilterSchema,
    ContactBankAccountUpdateSchema,
)
from contact.services import ContactBankAccountService, ContactService
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin

from contact.tests.test_services.common_contact import (
    CONTACT_ARAGORN_ID,
    CONTACT_BILBON_ID,
    CONTACT_SAM_ID,
    CONTACT_UNKNOWN_ID,
)
from contact.tests.test_services.common_contact_bank_account import (
    ACCOUNT_ARAGORN_ID,
    ACCOUNT_SAM_BE_ID,
    ACCOUNT_SAM_FR_ID,
    ACCOUNT_UNKNOWN_ID,
    IBAN_ARAGORN,
    IBAN_SAM_BE,
    IBAN_SAM_FR,
    ContactBankAccountServiceCommonMixin,
)

ALL_ACCOUNT_IDS = [ACCOUNT_SAM_BE_ID, ACCOUNT_SAM_FR_ID, ACCOUNT_ARAGORN_ID]

IBAN_BILBON = "GB29NWBK60161331926819"

ALREADY_HELD = "This contact already has this bank account."


class ContactBankAccountServiceTest(ContactBankAccountServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `ContactBankAccountService`: create, read, update, delete.

    No access rules tests: no `BaseRule` is registered for `ContactBankAccount`
    nor for `Contact`, through which the holder is resolved.
    """

    payload_create = {"contact": CONTACT_BILBON_ID, "iban": IBAN_BILBON}

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ContactBankAccountService, user=self.user_frodon)

    # ------------------------------------------
    # Create
    # ------------------------------------------

    @parameterized.expand(
        [
            ("required fields only", {}, {"iban": IBAN_BILBON, "bic": None, "sequence": 10}),
            ("with a bic and a sequence", {"bic": "NWBKGB2L", "sequence": 3}, {"iban": IBAN_BILBON, "bic": "NWBKGB2L", "sequence": 3}),
            # Compacted by the schema, then by the QuerySet.
            ("as printed", {"iban": "gb29 nwbk 6016 1331 9268 19", "bic": "nwbk gb 2l"}, {"iban": IBAN_BILBON, "bic": "NWBKGB2L", "sequence": 10}),
            # A joint account: the unicity is per contact.
            ("an account Sam holds too", {"iban": IBAN_SAM_BE}, {"iban": IBAN_SAM_BE, "bic": None, "sequence": 10}),
        ]
    )
    def test_create(self, label, values, expected_values):
        # The roles, the contact, the transaction, the insert, and the access
        # rules checked on the rows written.
        with self.assertNumQueries(6):
            instances = async_to_sync(self.service.create)([ContactBankAccountCreateSchema(**{**self.payload_create, **values})])

        self.assertEqual(len(instances), 1)
        account = ContactBankAccount.objects.get(pk=instances[0].pk)
        self.assertEqual(account.contact_id, CONTACT_BILBON_ID)
        self.assertEqual({name: getattr(account, name) for name in expected_values}, expected_values)

    @parameterized.expand(
        [
            # Built unvalidated, as another caller than the API could: the
            # validators of the fields are enforced by `to_internal_values`.
            ("wrong check digits", {"iban": "GB29NWBK60161331926818"}, 0, {0: ["iban"]}),
            ("a malformed bic", {"bic": "NWBK"}, 0, {0: ["bic"]}),
            ("no iban", {"iban": None}, 0, {0: ["iban"]}),
            # The database constraint, unkeyed.
            ("an account Sam already holds", {"contact": CONTACT_SAM_ID, "iban": IBAN_SAM_FR}, 6, {"__all__": ["__all__"]}),
        ]
    )
    def test_create_invalid(self, label, values, query_count, errors):
        data = ContactBankAccountCreateSchema.model_construct(**{**self.payload_create, **values})

        with self.assertNumQueries(query_count):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.create)([data])

        self.assertEqual({key: list(value) for key, value in ctx.exception.dict().items()}, errors)
        self.assertEqual(ContactBankAccount.objects.count(), 3)

    def test_create_invalid_message(self):
        data = ContactBankAccountCreateSchema(contact=CONTACT_SAM_ID, iban=IBAN_SAM_FR)

        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.create)([data])

        self.assertEqual(ctx.exception.dict(), {"__all__": {"__all__": [ALREADY_HELD]}})

    def test_create_refuses_a_dict(self):
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                async_to_sync(self.service.create)([self.payload_create])

        self.assertEqual(ContactBankAccount.objects.count(), 3)

    @parameterized.expand(
        [
            ("an unknown contact", CONTACT_UNKNOWN_ID),
            ("a malformed id", "not-a-ulid"),
        ]
    )
    def test_create_relations(self, label, contact_id):
        data = ContactBankAccountCreateSchema.model_construct(**{**self.payload_create, "contact": contact_id})

        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.create)([data])

        self.assertEqual({key: list(value) for key, value in ctx.exception.dict().items()}, {0: ["contact"]})
        self.assertEqual(ContactBankAccount.objects.count(), 3)

    @parameterized.expand(
        [
            ("every input valid", [IBAN_BILBON, "NL91ABNA0417164300"], None),
            # All or nothing: the valid first input is not written either.
            ("the second input invalid", [IBAN_BILBON, "NL91ABNA0417164301"], 1),
        ]
    )
    def test_create_batch(self, label, ibans, error_key):
        data = [ContactBankAccountCreateSchema.model_construct(contact=CONTACT_BILBON_ID, iban=iban) for iban in ibans]

        if error_key is None:
            instances = async_to_sync(self.service.create)(data)
            self.assertEqual([account.iban for account in instances], ibans)
            self.assertEqual(ContactBankAccount.objects.filter(contact_id=CONTACT_BILBON_ID).count(), 2)
        else:
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.create)(data)
            self.assertEqual(list(ctx.exception.dict()), [error_key])
            self.assertFalse(ContactBankAccount.objects.filter(contact_id=CONTACT_BILBON_ID).exists())

    def test_default_values(self):
        with self.assertNumQueries(0):
            values = async_to_sync(self.service.default_values)(None)

        self.assertEqual({name: value for name, value in values.items() if value is not None}, {"sequence": 10})

    # ------------------------------------------
    # Read
    # ------------------------------------------

    @parameterized.expand(
        [
            ("no filter", None, ALL_ACCOUNT_IDS),
            ("a contact", {"contact_id": CONTACT_SAM_ID}, [ACCOUNT_SAM_BE_ID, ACCOUNT_SAM_FR_ID]),
            ("a search term in the iban", ContactBankAccountFilterSchema(search="de89"), [ACCOUNT_ARAGORN_ID]),
            ("a search term in the bic", ContactBankAccountFilterSchema(search="geba"), [ACCOUNT_SAM_BE_ID]),
            ("nothing matches", ContactBankAccountFilterSchema(search="XX"), []),
        ]
    )
    def test_read_filters(self, label, filters, expected_pks):
        with self.assertNumQueries(2):
            pks = [account.pk for account in async_to_sync(self.service.read)(filters)]

        self.assertCountEqual(pks, expected_pks)

    @parameterized.expand(
        [
            ("by sequence", ["sequence"], [ACCOUNT_SAM_BE_ID, ACCOUNT_SAM_FR_ID, ACCOUNT_ARAGORN_ID]),
            ("by iban, descending", ["-iban"], [ACCOUNT_SAM_FR_ID, ACCOUNT_ARAGORN_ID, ACCOUNT_SAM_BE_ID]),
        ]
    )
    def test_read_ordering(self, label, ordering, expected_pks):
        with self.assertNumQueries(2):
            pks = [account.pk for account in async_to_sync(self.service.read)(ordering=ordering)]

        self.assertEqual(pks, expected_pks)

    def test_read_fields(self):
        with self.assertNumQueries(2):
            accounts = list(async_to_sync(self.service.read)({"id": ACCOUNT_SAM_BE_ID}, fields=["id", "iban"]))

        self.assertEqual([account.iban for account in accounts], [IBAN_SAM_BE])
        self.assertIn("bic", accounts[0].get_deferred_fields())

    # ------------------------------------------
    # Update
    # ------------------------------------------

    @parameterized.expand(
        [
            ("the iban", {"iban": IBAN_BILBON}, {"iban": IBAN_BILBON, "bic": "GEBABEBB", "sequence": 1}),
            ("the bic, removed", {"bic": None}, {"iban": IBAN_SAM_BE, "bic": None, "sequence": 1}),
            ("the bic, as printed", {"bic": "kred be bb"}, {"iban": IBAN_SAM_BE, "bic": "KREDBEBB", "sequence": 1}),
        ]
    )
    def test_update(self, label, payload, expected_values):
        with self.assertNumQueries(5):
            count, queryset = async_to_sync(self.service.update)(
                {"id": ACCOUNT_SAM_BE_ID}, ContactBankAccountUpdateSchema(**payload)
            )

        self.assertEqual(count, 1)
        self.assertEqual([account.pk for account in queryset], [ACCOUNT_SAM_BE_ID])
        account = ContactBankAccount.objects.get(pk=ACCOUNT_SAM_BE_ID)
        self.assertEqual({name: getattr(account, name) for name in expected_values}, expected_values)

    def test_update_partial(self):
        async_to_sync(self.service.update)({"id": ACCOUNT_ARAGORN_ID}, ContactBankAccountUpdateSchema(sequence=1))

        account = ContactBankAccount.objects.get(pk=ACCOUNT_ARAGORN_ID)
        self.assertEqual((account.iban, account.bic, account.sequence), (IBAN_ARAGORN, "DEUTDEFF500", 1))

    @parameterized.expand(
        [
            ("an iban Sam already holds", ContactBankAccountUpdateSchema(iban=IBAN_SAM_FR), {"__all__": ["__all__"]}),
            ("wrong check digits", ContactBankAccountUpdateSchema.model_construct(iban="BE71096123456768"), {0: ["iban"]}),
            ("a malformed bic", ContactBankAccountUpdateSchema.model_construct(bic="GEBA"), {0: ["bic"]}),
            ("iban set to null", ContactBankAccountUpdateSchema.model_construct(iban=None), {0: ["iban"]}),
        ]
    )
    def test_update_invalid(self, label, data, errors):
        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.update)({"id": ACCOUNT_SAM_BE_ID}, data)

        self.assertEqual({key: list(value) for key, value in ctx.exception.dict().items()}, errors)
        account = ContactBankAccount.objects.get(pk=ACCOUNT_SAM_BE_ID)
        self.assertEqual((account.iban, account.bic), (IBAN_SAM_BE, "GEBABEBB"))

    def test_update_refuses_a_dict(self):
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                async_to_sync(self.service.update)({"id": ACCOUNT_SAM_BE_ID}, {"sequence": 5})

        self.assertEqual(ContactBankAccount.objects.get(pk=ACCOUNT_SAM_BE_ID).sequence, 1)

    def test_update_batch(self):
        count, queryset = async_to_sync(self.service.update)(
            {"contact_id": CONTACT_SAM_ID}, ContactBankAccountUpdateSchema(sequence=7)
        )

        self.assertEqual(count, 2)
        self.assertCountEqual([account.pk for account in queryset], [ACCOUNT_SAM_BE_ID, ACCOUNT_SAM_FR_ID])
        self.assertEqual(
            dict(ContactBankAccount.objects.values_list("pk", "sequence")),
            {ACCOUNT_SAM_BE_ID: 7, ACCOUNT_SAM_FR_ID: 7, ACCOUNT_ARAGORN_ID: 10},
        )

    def test_update_not_found(self):
        count, queryset = async_to_sync(self.service.update)(
            {"id": ACCOUNT_UNKNOWN_ID}, ContactBankAccountUpdateSchema(sequence=1)
        )

        self.assertEqual((count, list(queryset)), (0, []))

    def test_update_does_not_move_an_account(self):
        # The update schema has no `contact`: what a client sends is dropped.
        data = ContactBankAccountUpdateSchema(contact=CONTACT_ARAGORN_ID)

        self.assertNotIn("contact", data.model_dump())

    # ------------------------------------------
    # Delete
    # ------------------------------------------

    @parameterized.expand(
        [
            ("an account", {"id": ACCOUNT_SAM_BE_ID}, 1, [ACCOUNT_SAM_FR_ID, ACCOUNT_ARAGORN_ID]),
            ("the accounts of a contact", {"contact_id": CONTACT_SAM_ID}, 2, [ACCOUNT_ARAGORN_ID]),
            ("nothing matches", {"id": ACCOUNT_UNKNOWN_ID}, 0, ALL_ACCOUNT_IDS),
        ]
    )
    def test_delete(self, label, filters, affected, remaining_pks):
        count = async_to_sync(self.service.delete)(filters)

        self.assertEqual(count, affected)
        self.assertCountEqual(ContactBankAccount.objects.values_list("pk", flat=True), remaining_pks)
        # The contacts stay.
        self.assertTrue(Contact.objects.filter(pk=CONTACT_SAM_ID).exists())

    def test_delete_the_contact(self):
        # `CASCADE`: the accounts go with their holder.
        async_to_sync(self.get_service(ContactService, user=self.user_frodon).delete)({"id": CONTACT_SAM_ID})

        self.assertCountEqual(ContactBankAccount.objects.values_list("pk", flat=True), [ACCOUNT_ARAGORN_ID])
