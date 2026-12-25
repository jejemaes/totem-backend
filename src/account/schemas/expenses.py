"""Schemas for `account.Expense`.

`ExpenseCreateSchema` carries an actual uploaded file, as `DocumentCreateSchema`:
the controller accepts `multipart/form-data` and declares the file as a
parameter of its own.
"""

from datetime import date
from typing import Optional

from ninja.files import UploadedFile
from pydantic import Field, field_validator

from contact.schemas import ContactDisplayNameSchema
from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from account.models import Expense

from .account_categories import AccountCategoryDisplayNameSchema
from .accounts import AccountDisplayNameSchema

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------

EXPENSE_FIELDS = [
    "type", "name", "reference", "date", "due_date", "contact", "account", "category", "description",
    "amount_subtotal", "amount_tax", "currency_code",
]


class ExpenseDisplayNameSchema(ModelSchema):
    class Meta:
        model = Expense
        fields = ["id", "number", "name", "reference"]


class ExpenseSchema(ModelSchema):
    contact: Optional[ContactDisplayNameSchema] = None
    account: Optional[AccountDisplayNameSchema] = None
    category: Optional[AccountCategoryDisplayNameSchema] = None

    class Meta:
        model = Expense
        fields = [
            "id",
            "number",
            "status",
            *EXPENSE_FIELDS,
            "file_content",
            "file_mimetype",
            "ocr_provider",
            "ocr_raw_text",
            "amount_total",
            "amount_paid",
            "amount_residual",
            "payment_status",
            "create_date",
            "update_date",
        ]
        optional_fields = "__all__"

    # See `DocumentSchema._stored_path_to_url`: a list serializes the bare stored
    # path, a retrieve the `.url` of the `FieldFile`.
    @field_validator("file_content", mode="before", check_fields=False)
    @classmethod
    def _stored_path_to_url(cls, value, info):
        if value == "":
            return None
        if isinstance(value, str) and not value.startswith("/"):
            return Expense._meta.get_field(info.field_name).storage.url(value)
        return value


class ExpenseCreateSchema(ModelSchema):
    # The generated field would be a `str`, which cannot carry bytes; see
    # `MediaCreateSchema.content`.
    file_content: Optional[UploadedFile] = None

    class Meta:
        model = Expense
        fields = [*EXPENSE_FIELDS, "file_content"]
        # All of them: a draft may be incomplete, `confirm` requires what it needs.
        optional_fields = "__all__"


class ExpenseCreateFormSchema(ModelSchema):
    """The form fields of a creation, sent as `multipart/form-data` beside the
    `file_content` part: `ExpenseCreateSchema` without the file (see
    `ExpenseController`)."""

    class Meta:
        model = Expense
        fields = EXPENSE_FIELDS
        optional_fields = "__all__"


class ExpenseUpdateSchema(ModelSchema):
    class Meta:
        model = Expense
        fields = EXPENSE_FIELDS
        optional_fields = "__all__"


# No `number` in any write schema: assigned at creation. No `status`: changed by
# the reset, confirm and cancel actions only. No `file_content` in the
# update schema: `queryset.update()` skips `FileField.pre_save`, so a new file
# would never reach the storage. `file_mimetype` and the paid amounts are in no
# write schema: derived. Neither is `amount_total`, the subtotal plus the tax.
# Nor the `ocr_*` fields: set by `ExpenseService.upload` from the provider's
# answer. `ocr_data`, that raw answer, is in no schema at all: vendor-shaped and
# large, read in the admin.


class ExpenseUploadFormSchema(ModelSchema):
    """The form fields of an upload of scanned expenses, sent as
    `multipart/form-data` beside the `files` parts: the defaults of every
    expense of the batch, completing what the OCR reads on each file (see
    `ExpenseService.upload`)."""

    class Meta:
        model = Expense
        fields = ["type", "account", "category"]
        optional_fields = "__all__"

# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class ExpenseFilterSchema(FilterSchema):
    # The selection of the reset, confirm and cancel actions, above all.
    id: MultiValue(str, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the expenses.",
    )
    contact: MultiValue(str, allow_null=False) = Field(
        None,
        q="contact__id",
        title="Contact",
        description="Comma-separated identifiers of the suppliers.",
    )
    account: MultiValue(str, allow_null=False) = Field(
        None,
        q="account__id",
        title="Account",
        description="Comma-separated identifiers of the accounts.",
    )
    category: MultiValue(str) = Field(
        None,
        q="category__id",
        title="Default Category",
        description="Comma-separated identifiers of the categories, `null` for the expenses without one.",
    )
    status: MultiValue(str, allow_null=False) = Field(
        None,
        q="status",
        title="Status",
        description="Comma-separated statuses (`draft`, `done`, `cancelled`).",
    )
    type: MultiValue(str, allow_null=False) = Field(
        None,
        q="type",
        title="Type",
        description="Comma-separated types (`invoice`, `receipt`).",
    )
    payment_status: MultiValue(str, allow_null=False) = Field(
        None,
        q="payment_status",
        title="Payment Status",
        description="Comma-separated payment statuses (`not_paid`, `partially_paid`, `paid`).",
    )
    date_from: Optional[date] = Field(
        None,
        q="date__gte",
        title="From",
        description="Expenses on or after this date.",
    )
    date_to: Optional[date] = Field(
        None,
        q="date__lte",
        title="To",
        description="Expenses on or before this date.",
    )
    search: Optional[str] = Field(
        None,
        q=["number__icontains", "name__icontains", "reference__icontains"],
        title="Search Term",
        description="Search term in the number, the name or the reference.",
    )
