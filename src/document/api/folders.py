from typing import List

from ninja import FilterSchema, Query, Schema
from ninja.errors import HttpError

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import DisplayNameModelControllerMixin, ModelController, route
from document.schemas import (
    DocumentFolderCreateSchema,
    DocumentFolderDisplayNameSchema,
    DocumentFolderFilterSchema,
    DocumentFolderSchema,
    DocumentFolderTreeNodeSchema,
    DocumentFolderTreeQuery,
    DocumentFolderUpdateSchema,
)
from document.services import DocumentFolderService
from totem.api import api_v1
from user.security import TokenHasScopePermission, TokenHasScopePermissionModelControllerMixin


class DocumentFolderController(
    TokenHasScopePermissionModelControllerMixin,
    DisplayNameModelControllerMixin,
    ModelController,
):
    """`/tree/` reads the folders as trees, nested, in one request: what the
    list gives flat and paginated (`?parent=`, `?root=`)."""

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

    # Actions

    # Written in the class body, so registered before `/{id}/` (see
    # `BaseController.add_routes_to`): otherwise `GET /tree/` would be the
    # retrieve of the id "tree", and answer 404.
    @route.get(
        "/tree/",
        response=List[DocumentFolderTreeNodeSchema],
        permissions=[TokenHasScopePermission(["totem.documentfolder.read"])],
        operation_id="documentFolderTree",
        summary="Read the Tree of Document Folders",
        tags=["Document Folder"],
    )
    async def tree(self, request, query: Query[DocumentFolderTreeQuery]):
        """Every tree of folders, as the list of their roots; with `root`, the
        tree of that folder alone, a list of one. Always a list: one shape to
        walk. Not paginated: a tree is 5 levels deep at most, and is read whole.

        An unknown `root` is a 404, not an empty list: a folder that does not
        exist is not a folder without content.
        """
        service = request.env.get(self.service)
        if query.root is None:
            roots = await service.read_forest()
        else:
            root = await service.read_tree(str(query.root))
            if root is None:
                raise HttpError(404, f"{self.model._meta.verbose_name.capitalize()} not found.")
            roots = [root]
        return [self._tree_node(node) for node in roots]

    @classmethod
    def _tree_node(cls, node):
        """A `TreeNode` as `DocumentFolderTreeNodeSchema` reads it. No query:
        the whole tree was loaded by the service.

        A node without data -- a folder an access rule hides, leaving its
        children under an empty node -- is left out with its subtree, rather
        than shown nameless: none is registered for the folders yet, and when
        one is, what a hidden folder shows is its decision to make.
        """
        project = node.data.project
        return {
            "id": node.data.pk,
            "name": node.data.name,
            "project": {"id": project.pk, "code": project.code, "name": project.name} if project else None,
            "children": [cls._tree_node(child) for child in node.children if child.data is not None],
        }
