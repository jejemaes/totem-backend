from typing import Optional

from pydantic import Field
from ulid import ULID

from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from contact.models import ContactTag

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------


class ContactTagDisplayNameSchema(ModelSchema):
    class Meta:
        model = ContactTag
        fields = ["id", "name", "color"]


class ContactTagSchema(ModelSchema):
    class Meta:
        model = ContactTag
        fields = ["id", "name", "color"]
        optional_fields = "__all__"


class ContactTagCreateSchema(ModelSchema):
    class Meta:
        model = ContactTag
        fields = ["name", "color"]


class ContactTagUpdateSchema(ModelSchema):
    class Meta:
        model = ContactTag
        fields = ["name", "color"]
        optional_fields = "__all__"


# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class ContactTagFilterSchema(FilterSchema):
    id: MultiValue(ULID, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the tags.",
    )
    name: Optional[str] = Field(
        None,
        q="name__icontains",
        title="Name",
        description="Search term in the tag name.",
    )
    search: Optional[str] = Field(
        None,
        q=["name__icontains"],
        title="Search Term",
        description="Search term in the tag name.",
    )
