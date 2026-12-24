from ninja import Query
from ninja.errors import ValidationError

from authentication.authenticators import ApiKeyAuth, JWTAuth
from base.schemas import get_configuration_schemas
from base.services import ConfigurationParameterService
from core.api import BaseController, route
from core.services import ServiceValidationMultiError
from totem.api import api_v1
from user.security import TokenHasScopePermission

__all__ = ["ConfigurationController"]

# Built here, at import, from every `config` module discovered before the `api`
# ones: what the routes below are typed with, and the registry is frozen from now.
ConfigurationSchema, ConfigurationUpdateSchema, ConfigurationQuerySchema = get_configuration_schemas()


class ConfigurationController(BaseController):
    """The configuration parameters every app declares, read and written at once.

    A plain `BaseController`: the resource is keyed by parameter name, with no pk
    and none of the CRUD operations `permission_map` maps to scopes, so the scopes
    go on the routes, as for `HtmlWidgetController`.
    """

    api = api_v1

    path_prefix = "/configuration/"
    auth = [JWTAuth(), ApiKeyAuth()]

    @route.get(
        "/",
        response=ConfigurationSchema,
        permissions=[TokenHasScopePermission(["totem.configuration.read"])],
        operation_id="configurationRead",
        summary="Read the Configuration Parameters",
        tags=["Configuration"],
        # A parameter left out by `?fields=` is left out of the response, rather
        # than rendered as null.
        exclude_unset=True,
    )
    async def configuration_read(self, request, query: Query[ConfigurationQuerySchema]):
        # No `fields` at all when no parameter is registered.
        return await request.env.get(ConfigurationParameterService).read_values(
            getattr(query, "fields", None)
        )

    @route.patch(
        "/",
        response=ConfigurationSchema,
        permissions=[TokenHasScopePermission(["totem.configuration.update"])],
        operation_id="configurationUpdate",
        summary="Update the Configuration Parameters",
        tags=["Configuration"],
    )
    async def configuration_update(self, request, request_body: ConfigurationUpdateSchema):
        try:
            return await request.env.get(ConfigurationParameterService).update_values(request_body)
        except ServiceValidationMultiError as exc:
            # As `BaseModelController.service_validation_error_to_api_error`, with no
            # renaming to do: a parameter has the same name on both sides.
            raise ValidationError([
                {
                    "type": "validation_error",
                    "loc": ["body", "request_body", field],
                    "msg": ".".join(messages),
                    "ctx": {"key": key},
                }
                for key, error_dict in exc.dict().items()
                for field, messages in error_dict.items()
            ])
