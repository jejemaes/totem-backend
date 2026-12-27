from django.conf import settings

from authentication.authenticators import ApiKeyAuth, JWTAuth
from base.schemas import SystemSchema
from base.services import ConfigurationParameterService
from core.api import BaseController, route
from totem.api import api_v1
from user.security import IsAuthenticated

__all__ = ["SystemController"]


class SystemController(BaseController):
    """ The setup of the deployment, as far as a client needs to know it.

    A plain `BaseController`, without service of its own: it reads settings, and
    the few configuration parameters every user needs, picked one by one rather
    than requiring the configuration read scope, which would hand over all of them.
    """
    api = api_v1

    path_prefix = "/system/"
    auth = [JWTAuth(), ApiKeyAuth()]

    @route.get(
        "/",
        response=SystemSchema,
        permissions=[IsAuthenticated],
        operation_id="systemRead",
        summary="Read the System Setup",
        tags=["System"],
    )
    async def system_read(self, request):
        # Through the service: the default when never written, and a stale row ignored.
        values = await request.env.get(ConfigurationParameterService).read_values(["base_default_currency"])
        return {
            "vat_api_setup": settings.VAT_CBEAPI_KEY is not None,
            "default_currency": values["base_default_currency"],
        }
