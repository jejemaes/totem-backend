from django.test import SimpleTestCase
from parameterized import parameterized
from pydantic import ValidationError as PydanticValidationError

from contact.schemas import (
    ContactBankAccountCreateBodySchema,
    ContactBankAccountCreateSchema,
    ContactBankAccountUpdateSchema,
)

CONTACT_ID = "01JK0000000000000000000001"
IBAN = "MT84MALT011000012345MTLCAST001S"

SCHEMAS = (ContactBankAccountCreateSchema, ContactBankAccountCreateBodySchema, ContactBankAccountUpdateSchema)


class ContactBankAccountSchemaTest(SimpleTestCase):

    @parameterized.expand(
        [
            ("electronic form", IBAN, IBAN),
            # Longer than the column with its spaces: compacted before `max_length`.
            ("as printed, the longest", "mt84 malt 0110 0001 2345 mtlc ast0 01s", IBAN),
        ]
    )
    def test_iban_compacted(self, label, value, expected):
        for schema in SCHEMAS:
            self.assertEqual(schema(contact=CONTACT_ID, iban=value).iban, expected)

    @parameterized.expand(
        [
            ("electronic form", "DEUTDEFF500", "DEUTDEFF500"),
            # 14 characters with its spaces, for a column of 11.
            ("as printed", "deut de ff 500", "DEUTDEFF500"),
            ("blank", "   ", None),
        ]
    )
    def test_bic_compacted(self, label, value, expected):
        for schema in SCHEMAS:
            self.assertEqual(schema(contact=CONTACT_ID, iban=IBAN, bic=value).bic, expected)

    @parameterized.expand(
        [
            # The validators of the fields run in the schemas.
            ("wrong check digits", {"iban": "MT84MALT011000012345MTLCAST001T"}, "iban"),
            ("a malformed bic", {"iban": IBAN, "bic": "DEUTDEFF5"}, "bic"),
        ]
    )
    def test_invalid(self, label, payload, field):
        for schema in SCHEMAS:
            with self.assertRaises(PydanticValidationError) as ctx:
                schema(contact=CONTACT_ID, **payload)

            self.assertEqual([error["loc"][0] for error in ctx.exception.errors()], [field])

    @parameterized.expand(
        [
            ("the service's", ContactBankAccountCreateSchema, {"contact", "iban"}),
            # The contact comes from the path.
            ("the body", ContactBankAccountCreateBodySchema, {"iban"}),
        ]
    )
    def test_create_required_fields(self, label, schema, required):
        with self.assertRaises(PydanticValidationError) as ctx:
            schema()

        self.assertEqual({error["loc"][0] for error in ctx.exception.errors()}, required)
