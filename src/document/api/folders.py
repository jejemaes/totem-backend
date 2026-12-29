from typing import List

from ninja import FilterSchema, Schema

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import DisplayNameModelControllerMixin, ModelController
from document.schemas import (
    DocumentFolderCreateSchema,
    DocumentFolderDisplayNameSchema,
    DocumentFolderFilterSchema,
    DocumentFolderSchema,
    DocumentFolderUpdateSchema,
)
from document.services import DocumentFolderService
from totem.api import api_v1
from user.security import TokenHasScopePermissionModelControllerMixin


class DocumentFolderController(
    TokenHasScopePermissionModelControllerMixin,
    DisplayNameModelControllerMixin,
    ModelController,
):
    """No `/tree/` route: `DocumentFolderService.read_tree` is for the server.
    A client reads the tree level by level (`?parent=`), or a subtree at once
    (`?root=`)."""

    api = api_v1
    service = DocumentFolderService

    path_prefix = "/document/folders/"
    auth = [JWTAuth(), ApiKeyAuth()]
    permission_map = {
        "read": ["totem.documentfolder.read"],
        "create": ["totem.documentfolder.create"],
        "update": ["totem.documentfolder.update"],
        # Not optional: without it DELETE would be open to any authenticated
        # token, see `MediaController`.
        "delete": ["totem.documentfolder.delete"],
        "display_name": ["totem.documentfolder.read"],
    }

    list_response_schema: Schema = List[DocumentFolderSchema]
    list_filter_schema: FilterSchema = DocumentFolderFilterSchema
    # `parent_path` is deliberately absent: it is readable, but ordering on it
    # is a tree traversal a client gets for free by sorting the paths itself.
    list_ordering_fields = ["name", "create_date", "update_date"]
    list_ordering_default_fields = ["name"]

    retrieve_response_schema: Schema = DocumentFolderSchema
    create_request_schema = DocumentFolderCreateSchema
    create_response_schema = DocumentFolderSchema
    update_request_schema = DocumentFolderUpdateSchema
    update_response_schema = DocumentFolderSchema
    display_name_response_schema = DocumentFolderDisplayNameSchema
