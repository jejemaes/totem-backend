from typing import List, Optional

from ninja import Schema
from pydantic import Field, field_validator
from stdnum.be import vat as stdnum_be_vat
from stdnum.exceptions import ValidationError as StdnumValidationError
from ulid import ULID

from base.schemas import CountryDisplayNameSchema
from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from contact.models import Contact

from .contact_tags import ContactTagDisplayNameSchema

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------

ADDRESS_FIELDS = ["number", "street", "zip", "city", "country"]


class ContactDisplayNameSchema(ModelSchema):
    # `display_name` rather than the first and last names: a company has neither.
    class Meta:
        model = Contact
        fields = ["id", "display_name", "is_company"]


class ContactSchema(ModelSchema):

    # Without these annotations a relation serializes to its bare primary key.
    # They also drive the prefetching: `extract_orm_fields_map` walks into the
    # sub-schema and `queryset_fetch_fields` turns it into a `Prefetch`, which an
    # async route needs to serialize outside of any `sync_to_async`.
    country: Optional[CountryDisplayNameSchema] = None
    tags: Optional[List[ContactTagDisplayNameSchema]] = None
    parent: Optional[ContactDisplayNameSchema] = None

    class Meta:
        model = Contact
        fields = [
            "id",
            "is_company",
            "display_name",
            "name",
            "vat",
            "parent",
            "first_name",
            "last_name",
            "email",
            "mobile",
            "birth_date",
            *ADDRESS_FIELDS,
            "tags",
            "create_date",
            "update_date",
        ]
        optional_fields = "__all__"


class ContactCreateSchema(ModelSchema):
    class Meta:
        model = Contact
        fields = [
            "is_company",
            "name",
            "vat",
            "parent",
            "first_name",
            "last_name",
            "email",
            "mobile",
            "birth_date",
            *ADDRESS_FIELDS,
            "tags",
        ]


class ContactUpdateSchema(ModelSchema):
    class Meta:
        model = Contact
        fields = [
            "is_company",
            "name",
            "vat",
            "parent",
            "first_name",
            "last_name",
            "email",
            "mobile",
            "birth_date",
            *ADDRESS_FIELDS,
            "tags",
        ]
        optional_fields = "__all__"


# ----------------------------------------------------
# Company Lookup Schemas
# ----------------------------------------------------


class CompanyVatPathParam(Schema):
    vat: str = Field(
        ...,
        description="Belgian VAT number, with or without the `BE` prefix, dots or spaces.",
    )

    @field_validator("vat")
    @classmethod
    def validate_vat(cls, value):
        # Checked here, check digits included, so that a typo is a 422 and never
        # costs a call to the register. The register is Belgian: so is the number.
        try:
            return stdnum_be_vat.validate(value)
        except StdnumValidationError as exc:
            # `ValueError`, which pydantic reports as a validation error: the
            # error of stdnum is not one.
            raise ValueError("Not a valid Belgian VAT number.") from exc


class CompanySearchQuery(Schema):
    search: str = Field(
        ...,
        min_length=2,
        title="Search Term",
        description="Search term in the name of the company.",
    )


# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class ContactFilterSchema(FilterSchema):
    id: MultiValue(ULID, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the contacts.",
    )
    email: Optional[str] = Field(
        None,
        q="email__icontains",
        title="Email",
        description="Search term in the email.",
    )
    city: Optional[str] = Field(
        None,
        q="city__icontains",
        title="City",
        description="Search term in the city.",
    )
    country: MultiValue(str) = Field(
        None,
        q="country__code",
        title="Country",
        description="Comma-separated ISO 3166-1 alpha-2 codes of the countries, `null` "
        "for the contacts without one.",
    )
    is_company: Optional[bool] = Field(
        None,
        q="is_company",
        title="Is a Company",
        description="`true` for the companies only, `false` for the persons only.",
    )
    # `ULID` rather than `str`: a malformed id is refused (422) instead of
    # silently matching nothing.
    parent: Optional[ULID] = Field(
        None,
        q="parent__id",
        title="Company",
        description="Identifier of the company the persons must belong to.",
    )
    tag: Optional[ULID] = Field(
        None,
        q="tags__id",
        title="Tag",
        description="Identifier of a tag the contact must carry.",
    )
    search: Optional[str] = Field(
        None,
        q=["display_name__icontains", "email__icontains", "vat__icontains"],
        title="Search Term",
        description="Search term in the name (of a person or a company), the email or "
        "the VAT number.",
    )
