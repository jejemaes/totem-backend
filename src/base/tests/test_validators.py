from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from parameterized import parameterized

from base.validators import compact_bic, compact_iban, validate_bic, validate_iban


class BankIdentifierValidatorsTest(SimpleTestCase):
    """ The IBAN and BIC helpers shared by the payment methods and the bank
    accounts of the contacts. """

    # ------------------------------------------
    # IBAN
    # ------------------------------------------

    @parameterized.expand(
        [
            ("electronic form", "BE71096123456769", "BE71096123456769"),
            ("as printed", "be71 0961 2345 6769", "BE71096123456769"),
            ("blank", "   ", None),
            ("none", None, None),
        ]
    )
    def test_compact_iban(self, label, value, expected):
        self.assertEqual(compact_iban(value), expected)

    @parameterized.expand(
        [
            ("belgian", "BE71096123456769"),
            ("french", "FR7630006000011234567890189"),
            ("german", "DE89370400440532013000"),
            # Any formatting: judged in its electronic form.
            ("as printed", "gb29 nwbk 6016 1331 9268 19"),
        ]
    )
    def test_validate_iban_valid(self, label, value):
        validate_iban(value)

    @parameterized.expand(
        [
            ("wrong check digits", "BE71096123456768", "The check digits of this IBAN are wrong."),
            # Valid check digits, two digits short: `python-stdnum` reports the
            # structure of the country, not its length, hence the generic message.
            ("too short for its country", "BE340961234567", "This is not an IBAN."),
            ("unknown country", "XX07539007547034", "This IBAN has an unknown country or an invalid bank account."),
            # Valid check digits, but the Belgian account key is wrong.
            ("invalid belgian account", "BE68539007547034", "This IBAN has an unknown country or an invalid bank account."),
            ("not an iban", "BE68-5390!", "This is not an IBAN."),
        ]
    )
    def test_validate_iban_invalid(self, label, value, message):
        with self.assertRaises(ValidationError) as ctx:
            validate_iban(value)

        self.assertEqual(ctx.exception.code, "invalid_iban")
        self.assertEqual(ctx.exception.message, message)

    # ------------------------------------------
    # BIC
    # ------------------------------------------

    @parameterized.expand(
        [
            ("electronic form", "GEBABEBB", "GEBABEBB"),
            ("as printed", "deut de ff 500", "DEUTDEFF500"),
            ("blank", "  ", None),
            ("none", None, None),
        ]
    )
    def test_compact_bic(self, label, value, expected):
        self.assertEqual(compact_bic(value), expected)

    @parameterized.expand(
        [
            ("without branch", "GEBABEBB"),
            ("with branch", "DEUTDEFF500"),
            ("as printed", "nwbk gb 2l"),
        ]
    )
    def test_validate_bic_valid(self, label, value):
        validate_bic(value)

    @parameterized.expand(
        [
            ("too short", "GEBABE", "A BIC has 8 or 11 characters."),
            ("between the two lengths", "DEUTDEFF5", "A BIC has 8 or 11 characters."),
            ("a digit in the country", "GEBAB3BB", "This is not a BIC."),
            ("punctuation", "GEBA*EBB", "This is not a BIC."),
        ]
    )
    def test_validate_bic_invalid(self, label, value, message):
        with self.assertRaises(ValidationError) as ctx:
            validate_bic(value)

        self.assertEqual(ctx.exception.code, "invalid_bic")
        self.assertEqual(ctx.exception.message, message)
