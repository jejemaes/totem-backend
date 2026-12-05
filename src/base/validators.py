from django.core.exceptions import ValidationError
from stdnum import bic as stdnum_bic
from stdnum import iban as stdnum_iban
from stdnum.exceptions import (
    InvalidChecksum,
    InvalidComponent,
    InvalidLength,
    ValidationError as StdnumValidationError,
)

# Bank identifiers, shared by the payment methods and the bank accounts of the
# contacts. Here rather than in `payment`, which depends on `contact`.

# The electronic form of an IBAN, the one stored: a country, two check digits, the
# bank account; upper case, no space.
IBAN_PATTERN = r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$"
# The electronic form of a BIC: the institution, its country, its location, and
# the optional branch; upper case, no space.
BIC_PATTERN = r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$"


def compact_iban(value):
    """The electronic form of an IBAN as typed, with spaces or in lower case;
    None for a blank one. Whatever it is: `validate_iban` judges it."""
    if value is None or not value.strip():
        return None
    return stdnum_iban.compact(value)


def validate_iban(value):
    """ISO 13616: a known country, its length, the mod-97 check digits, and the
    national bank account of the countries `python-stdnum` knows (the RIB key of a
    French one). Any formatting: the IBAN is judged in its electronic form, which
    `compact_iban` stores. Rather than written here: the length of each country is
    a table to maintain, which the library does."""
    try:
        stdnum_iban.validate(value)
    except InvalidChecksum:
        raise ValidationError("The check digits of this IBAN are wrong.", code="invalid_iban")
    except InvalidLength:
        raise ValidationError("This IBAN does not have the length of its country.", code="invalid_iban")
    except InvalidComponent:
        raise ValidationError("This IBAN has an unknown country or an invalid bank account.", code="invalid_iban")
    except StdnumValidationError:
        raise ValidationError("This is not an IBAN.", code="invalid_iban")


def compact_bic(value):
    """The electronic form of a BIC as typed; None for a blank one. As
    `compact_iban`: `validate_bic` judges it."""
    if value is None or not value.strip():
        return None
    return stdnum_bic.compact(value)


def validate_bic(value):
    """ISO 9362: 8 or 11 characters, letters where letters are due. A BIC has no
    check digit, and `python-stdnum` does not check its country against a list:
    a well-formed code for no bank passes."""
    try:
        stdnum_bic.validate(value)
    except InvalidLength:
        raise ValidationError("A BIC has 8 or 11 characters.", code="invalid_bic")
    except StdnumValidationError:
        raise ValidationError("This is not a BIC.", code="invalid_bic")
