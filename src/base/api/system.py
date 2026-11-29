from django.conf import settings

from authentication.authenticators import ApiKeyAuth, JWTAuth
from base.schemas import SystemSchema
from core.api import BaseController, route
from totem.api import api_v1
from user.security import IsAuthenticated

__all__ = ["SystemController"]


class SystemController(BaseController):
    """ The setup of the deployment, as far as a client needs to know it.

    A plain `BaseController`, without service: it reads settings and nothing from
    the database, so there is no access rule to apply and no scope to require.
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
        return {"vat_api_setup": settings.VAT_CBEAPI_KEY is not None}
