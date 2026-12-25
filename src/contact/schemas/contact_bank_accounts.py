from typing import Optional

from pydantic import Field, field_validator
from ulid import ULID

from base.validators import compact_bic, compact_iban
from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from contact.models import ContactBankAccount

from .contacts import ContactDisplayNameSchema

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------

BANK_ACCOUNT_FIELDS = ["sequence", "iban", "bic"]


class _CompactBankIdentifiersMixin:
    # Before the `max_length` of the column, which reads the electronic form: an
    # IBAN typed with its spaces is longer. As `PaymentMethodCreateSchema`.
    @field_validator("iban", mode="before", check_fields=False)
    @classmethod
    def _compact_iban(cls, value):
        return compact_iban(value) if isinstance(value, str) else value

    @field_validator("bic", mode="before", check_fields=False)
    @classmethod
    def _compact_bic(cls, value):
        return compact_bic(value) if isinstance(value, str) else value


class ContactBankAccountSchema(ModelSchema):
    contact: Optional[ContactDisplayNameSchema] = None

    class Meta:
        model = ContactBankAccount
        fields = ["id", "contact", *BANK_ACCOUNT_FIELDS]
        optional_fields = "__all__"


class ContactBankAccountCreateSchema(_CompactBankIdentifiersMixin, ModelSchema):
    """The input of the service: the contact is part of it."""

    class Meta:
        model = ContactBankAccount
        fields = ["contact", *BANK_ACCOUNT_FIELDS]
        optional_fields = ["sequence", "bic"]


class ContactBankAccountCreateBodySchema(_CompactBankIdentifiersMixin, ModelSchema):
    """The body of the nested API route: the contact comes from its path."""

    class Meta:
        model = ContactBankAccount
        fields = BANK_ACCOUNT_FIELDS
        optional_fields = ["sequence", "bic"]


class ContactBankAccountUpdateSchema(_CompactBankIdentifiersMixin, ModelSchema):
    """Without `contact`: an account does not move to another holder, it is
    deleted and created again under the new one."""

    class Meta:
        model = ContactBankAccount
        fields = BANK_ACCOUNT_FIELDS
        optional_fields = "__all__"


# No display name schema: nothing relates to an account yet.

# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class ContactBankAccountFilterSchema(FilterSchema):
    id: MultiValue(ULID, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the bank accounts.",
    )
    search: Optional[str] = Field(
        None,
        q=["iban__icontains", "bic__icontains"],
        title="Search Term",
        description="Search term in the IBAN or the BIC.",
    )
