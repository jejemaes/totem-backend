from typing import Optional

from pydantic import Field
from ulid import ULID

from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from account.models import Account
from project.schemas import ProjectDisplayNameSchema

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------


class AccountDisplayNameSchema(ModelSchema):
    class Meta:
        model = Account
        fields = ["id", "code", "name"]


class AccountSchema(ModelSchema):
    project: Optional[ProjectDisplayNameSchema] = None

    class Meta:
        model = Account
        fields = [
            "id",
            "code",
            "name",
            "description",
            "active",
            "project",
            "total_debit",
            "total_credit",
            "balance",
            "uncategorized_movement_count",
            "create_date",
            "update_date",
        ]
        optional_fields = "__all__"


class AccountCreateSchema(ModelSchema):
    class Meta:
        model = Account
        fields = ["code", "name", "description", "active"]
        optional_fields = ["description", "active"]


class AccountUpdateSchema(ModelSchema):
    class Meta:
        model = Account
        fields = ["code", "name", "description", "active"]
        optional_fields = "__all__"


# The totals and the count are in no request schema: derived from the movements,
# and refused there by `core.api.validation` anyway. Nor is `project`: an account
# is linked to its project when the project generates it, and never after.

# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class AccountFilterSchema(FilterSchema):
    id: MultiValue(ULID, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the accounts.",
    )
    active: Optional[bool] = Field(
        None,
        title="Active",
        description="Only the active, or only the inactive accounts.",
    )
    project: MultiValue(ULID) = Field(
        None,
        q="project__id",
        title="Project",
        description="Comma-separated identifiers of the projects, `null` for the "
        "accounts of no project.",
    )
    search: Optional[str] = Field(
        None,
        q=["code__icontains", "name__icontains"],
        title="Search Term",
        description="Search term in the code or the name.",
    )
