import datetime
import uuid
from typing import Optional

from django.db.models import Q
from ninja import Schema
from pydantic import ConfigDict, Field
from ulid import ULID

from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from user.schemas import UserDisplayNameSchema
from contact.schemas import ContactDisplayNameSchema
from account.models import Account, Budget
from document.models import DocumentFolder
from project.models import Project

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------


class ProjectDisplayNameSchema(ModelSchema):
    class Meta:
        model = Project
        fields = ["id", "code", "name"]


class ProjectAccountSchema(ModelSchema):
    """What `ProjectSchema.account` serializes to: `AccountDisplayNameSchema`,
    declared again here because `account.schemas` imports this module, for
    `AccountSchema.project`; importing it back would be a cycle."""

    class Meta:
        model = Account
        fields = ["id", "code", "name"]


class ProjectBudgetSchema(ModelSchema):
    """What `ProjectSchema.budget` serializes to: `BudgetDisplayNameSchema`,
    declared again here for the reason `ProjectAccountSchema` is."""

    class Meta:
        model = Budget
        fields = ["id", "name"]


class ProjectDocumentFolderSchema(ModelSchema):
    """What `ProjectSchema.document_folder` serializes to:
    `DocumentFolderDisplayNameSchema`, declared again here for the reason
    `ProjectAccountSchema` is."""

    class Meta:
        model = DocumentFolder
        fields = ["id", "name"]


class ProjectSchema(ModelSchema):
    user: Optional[UserDisplayNameSchema] = None
    contact: Optional[ContactDisplayNameSchema] = None
    # The reverse side of `Account.project`, so declared here rather than in
    # `Meta.fields`, which only takes the fields of the model. Rendered whoever
    # reads the project, account scopes or not: its name is the project's
    # anyway, and the account itself is read through its own routes, under
    # their scopes.
    account: Optional[ProjectAccountSchema] = None
    # The reverse side of `Budget.project`, rendered as the account is.
    budget: Optional[ProjectBudgetSchema] = None
    # The reverse side of `DocumentFolder.project`, rendered as the account is.
    document_folder: Optional[ProjectDocumentFolderSchema] = None

    class Meta:
        model = Project
        fields = [
            "id",
            "code",
            "name",
            "user",
            "contact",
            "status",
            "date_start",
            "date_end",
            "note",
            "active",
            "total_planned_amount",
            "total_practical_amount",
            "expense_count",
            "create_date",
            "update_date",
        ]
        optional_fields = "__all__"


class ProjectCreateSchema(ModelSchema):
    class Meta:
        model = Project
        fields = ["code", "name", "user", "contact", "note"]
        optional_fields = ["user", "contact", "note"]


class ProjectGenerateSchema(ProjectCreateSchema):
    """The body of `POST /project/projects/generate/`: a project, and what it
    generates along, chosen once and for good.

    An unknown key is refused rather than ignored, as the other bodies do: an
    option not implemented yet (`option_task`) would otherwise answer 201
    for a project that generated nothing of it.
    """

    model_config = ConfigDict(extra="forbid")

    option_document: bool = Field(
        False,
        title="Documents",
        description="Generate a folder, at the top, collecting the documents of the project.",
    )
    option_account: bool = Field(
        False,
        title="Account",
        description="Generate an account tracking the revenues and expenses of the project.",
    )
    option_budget: bool = Field(
        False,
        title="Budget",
        description="Generate a budget planning the revenues and expenses of the project, "
        "on its account: needs `option_account`.",
    )


class ProjectUpdateSchema(ModelSchema):
    class Meta:
        model = Project
        fields = ["code", "name", "user", "contact", "status", "note"]
        optional_fields = "__all__"


# No `active` in the create and update schemas: a project starts active, and is
# archived or restored through `toggle-archive` only, which carries it to what
# the project generated. No `status` in the create schema: a project starts
# created. No dates in either: they are stamped when the status moves (see
# `ProjectService`). No `option_*` in the update schema: the options are chosen
# once, when the project is generated. Nor the totals in either: read from the
# budget and the account.

# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class ProjectFilterSchema(FilterSchema):
    id: MultiValue(ULID, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the projects.",
    )
    name: Optional[str] = Field(
        None,
        q="name__icontains",
        title="Name",
        description="Search term in the name.",
    )
    code: Optional[str] = Field(
        None,
        q="code__icontains",
        title="Code",
        description="Search term in the code.",
    )
    # Typed after the column, see `BudgetFilterSchema.user`.
    user: MultiValue(uuid.UUID) = Field(
        None,
        q="user__id",
        title="Responsible",
        description="Comma-separated identifiers of the users in charge, `null` for "
        "the projects with none.",
    )
    contact: MultiValue(ULID) = Field(
        None,
        q="contact__id",
        title="Contact",
        description="Comma-separated identifiers of the contacts, `null` for the "
        "projects with none.",
    )
    active: Optional[bool] = Field(
        None,
        title="Active",
        description="Only the active, or only the archived projects.",
    )
    status: MultiValue(str, allow_null=False) = Field(
        None,
        q="status",
        title="Status",
        description="Comma-separated statuses (`created`, `running`, `finished`).",
    )
    date_start_from: Optional[datetime.datetime] = Field(
        None,
        q="date_start__gte",
        title="Start Date From",
        description="Projects that started running at or after this moment.",
    )
    date_start_to: Optional[datetime.datetime] = Field(
        None,
        q="date_start__lte",
        title="Start Date To",
        description="Projects that started running at or before this moment.",
    )
    date_end_from: Optional[datetime.datetime] = Field(
        None,
        q="date_end__gte",
        title="End Date From",
        description="Projects that finished at or after this moment.",
    )
    date_end_to: Optional[datetime.datetime] = Field(
        None,
        q="date_end__lte",
        title="End Date To",
        description="Projects that finished at or before this moment.",
    )
    has_account: Optional[bool] = Field(
        None,
        title="Has Account",
        description="Only the projects that generated an account, or only the others.",
    )
    has_document_folder: Optional[bool] = Field(
        None,
        title="Has Document Folder",
        description="Only the projects that generated a folder, or only the others.",
    )
    has_budget: Optional[bool] = Field(
        None,
        title="Has Budget",
        description="Only the projects that generated a budget, or only the others.",
    )
    search: Optional[str] = Field(
        None,
        q=["code__icontains", "name__icontains"],
        title="Search Term",
        description="Search term in the code or the name.",
    )

    def filter_has_account(self, value):
        if value is None:
            return Q()
        return Q(account__isnull=not value)

    def filter_has_document_folder(self, value):
        if value is None:
            return Q()
        return Q(document_folder__isnull=not value)

    def filter_has_budget(self, value):
        if value is None:
            return Q()
        return Q(budget__isnull=not value)


# ----------------------------------------------------
# Action Schemas
# ----------------------------------------------------


class ProjectToggleArchiveSchema(Schema):
    """The body of `POST /project/projects/toggle-archive/`: the projects
    `filters` selects, archived or restored, along with what they generated.

    `filters` is the filter schema of the list, as for `DocumentMoveSchema`.
    """

    filters: ProjectFilterSchema
    is_active: bool = Field(
        ...,
        title="Active",
        description="`false` to archive the projects, `true` to restore them.",
    )
