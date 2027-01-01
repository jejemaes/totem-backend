from typing import List

from ninja import FilterSchema, Schema

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import (
    BaseModelController,
    ListModelControllerMixin,
    RetrieveModelControllerMixin,
    UpdateModelControllerMixin,
    route,
)
from core.services import ServiceValidationMultiError
from totem.api import api_v1
from user.security import TokenHasScopePermission, TokenHasScopePermissionModelControllerMixin
from project.schemas import (
    ProjectFilterSchema,
    ProjectGenerateSchema,
    ProjectSchema,
    ProjectToggleArchiveSchema,
    ProjectUpdateSchema,
)
from project.services import ProjectService


class ProjectController(
    TokenHasScopePermissionModelControllerMixin,
    ListModelControllerMixin,
    RetrieveModelControllerMixin,
    UpdateModelControllerMixin,
    BaseModelController,
):
    """Composed by hand rather than a `ModelController`: a project is created
    through `generate` only, and never deleted. `ModelController` would register
    the generic creation, which generates nothing, and `DELETE /{id}/` with no
    scope at all (see `WebsiteController`).

    `generate` creates a project and what its options ask for; `toggle-archive`
    archives or restores a selection of projects, along with what they
    generated.
    """

    api = api_v1
    service = ProjectService

    path_prefix = "/project/projects/"
    auth = [JWTAuth(), ApiKeyAuth()]
    permission_map = {
        "read": ["totem.project.read"],
        "update": ["totem.project.update"],
    }

    list_response_schema: Schema = List[ProjectSchema]
    list_filter_schema: FilterSchema = ProjectFilterSchema
    # The totals and the count are virtual: nothing to order by.
    list_ordering_fields = ["code", "name", "status", "date_start", "date_end", "active", "create_date"]
    list_ordering_default_fields = ["code"]

    retrieve_response_schema: Schema = ProjectSchema
    update_request_schema = ProjectUpdateSchema
    update_response_schema = ProjectSchema

    # Actions

    # Written in the class body, so registered before `/{id}/` (see
    # `BaseController.add_routes_to`); a POST would not collide anyway.
    @route.post(
        "/generate/",
        response={201: ProjectSchema},
        permissions=[TokenHasScopePermission(["totem.project.create"])],
        operation_id="projectGenerate",
        summary="Generate Project",
        tags=["Project"],
    )
    async def generate(self, request, request_body: ProjectGenerateSchema):
        """Create a project and what its options ask for; see
        `ProjectService.generate`. What it generates needs no scope of its own."""
        service = request.env.get(self.service)
        try:
            project = await service.generate(request_body)
        except ServiceValidationMultiError as exc:
            raise self.service_validation_error_to_api_error(exc, ProjectSchema, loc_path=["body", "request_body"])
        # Refetched, as the generic creation does: the response reads the
        # account generated in the postprocess. Not through `browse`: the
        # creator gets back what they created.
        queryset = service.apply_query_fields(
            service.get_queryset().filter(pk=project.pk), self._response_orm_fields(ProjectSchema)
        )
        return 201, await queryset.afirst()

    @route.post(
        "/toggle-archive/",
        response={204: None},
        permissions=[TokenHasScopePermission(["totem.project.update"])],
        operation_id="projectToggleArchive",
        summary="Archive or Restore Projects",
        tags=["Project"],
    )
    async def toggle_archive(self, request, payload: ProjectToggleArchiveSchema):
        """Archive or restore the projects `filters` selects; see
        `ProjectService.toggle_archive`. Archiving a project is updating it: the
        scope of an update."""
        service = request.env.get(self.service)
        try:
            await service.toggle_archive(payload.filters, payload.is_active)
        except ServiceValidationMultiError as exc:
            # Located where ninja puts its own errors on this body, as for
            # `DocumentController.move`.
            raise self.service_validation_error_to_api_error(exc, None, loc_path=["body", "payload"])
        return 204, None
