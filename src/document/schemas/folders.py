from typing import List, Optional

from django.db.models import Q
from ninja import Schema
from pydantic import Field
from ulid import ULID

from core.api.filters import FilterSchema, MultiValue
from core.schemas import ModelSchema
from document.models import DocumentFolder
from project.schemas import ProjectDisplayNameSchema

# ----------------------------------------------------
# API Schemas
# ----------------------------------------------------


class DocumentFolderDisplayNameSchema(ModelSchema):
    """Declared first: `DocumentFolderSchema.parent` points back at this one."""

    class Meta:
        model = DocumentFolder
        fields = ["id", "name"]


class DocumentFolderSchema(ModelSchema):
    # Without the annotation the relation serializes to its bare pk, and is not
    # prefetched.
    parent: Optional[DocumentFolderDisplayNameSchema] = None
    project: Optional[ProjectDisplayNameSchema] = None

    class Meta:
        model = DocumentFolder
        fields = ["id", "name", "parent", "parent_path", "project", "create_date", "update_date"]
        optional_fields = "__all__"


class DocumentFolderCreateSchema(ModelSchema):
    class Meta:
        model = DocumentFolder
        fields = ["name", "parent"]
        optional_fields = ["parent"]


class DocumentFolderUpdateSchema(ModelSchema):
    class Meta:
        model = DocumentFolder
        fields = ["name", "parent"]
        optional_fields = "__all__"


# `project` is in neither write schema: a folder is linked to its project when
# the project generates it, and never after.
#
# `parent_path` is readable but never writable: it is the materialized path,
# derived by `DocumentFolderService` (see `ParentPathMixin`). Readable because a
# client builds the breadcrumb of a folder from it, with one `?id=` of the pks it
# holds.


class DocumentFolderTreeProjectSchema(Schema):
    """The project of a folder of the tree: `ProjectDisplayNameSchema`, as a
    plain schema for the reason the node is one."""

    id: str
    code: str
    name: str


class DocumentFolderTreeNodeSchema(Schema):
    """A folder of `GET /document/folders/tree/`, with the folders in it, at any
    depth. Built from the nodes of `read_tree` and `read_forest`, not from a
    model: no `ModelSchema`, and no `?fields=`."""

    id: str
    name: str
    # The project that generated the folder, which locks its name; null for
    # any other.
    project: Optional[DocumentFolderTreeProjectSchema] = None
    # Always present, empty for a leaf: a client walks the tree without testing
    # for the key.
    children: List["DocumentFolderTreeNodeSchema"] = []


DocumentFolderTreeNodeSchema.model_rebuild()


class DocumentFolderTreeQuery(Schema):
    root: Optional[ULID] = Field(
        None,
        title="Root",
        description="Identifier of a folder: its tree only. Every tree without it.",
    )


# ----------------------------------------------------
# Filters Schemas
# ----------------------------------------------------


class DocumentFolderFilterSchema(FilterSchema):
    id: MultiValue(ULID, allow_null=False) = Field(
        None,
        q="id",
        title="ID",
        description="Comma-separated identifiers of the folders.",
    )
    # `ULID` rather than `str`: a malformed id is refused (422) instead of
    # silently matching nothing.
    parent: MultiValue(ULID) = Field(
        None,
        q="parent__id",
        title="Parent",
        description="Comma-separated identifiers of the direct parent folders, `null` "
        "for the folders at the top.",
    )
    root: Optional[ULID] = Field(
        None,
        title="Root",
        description="Identifier of a folder: returns it and every folder below it.",
    )
    project: MultiValue(ULID) = Field(
        None,
        q="project__id",
        title="Project",
        description="Comma-separated identifiers of the projects, `null` for the "
        "folders of no project.",
    )
    search: Optional[str] = Field(
        None,
        q=["name__icontains"],
        title="Search Term",
        description="Search term in the name.",
    )

    def filter_root(self, value):
        """The folder and every folder below it, at any depth: as
        `MenuFilterSchema.filter_root`, a containment of `"<pk>/"`, which only
        matches a whole segment of a path."""
        if not value:
            return Q()
        return Q(parent_path__contains=f"{value}/")
