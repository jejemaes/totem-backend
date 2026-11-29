""" Client of cbeapi.be, the API of the CBE (Crossroads Bank for Enterprises), the
Belgian register of companies. The only module that knows its wire format: the
rest of the code gets the `CompanyResource` of its documentation as a dict.

Documentation: https://cbeapi.be/docs/api (spec: https://cbeapi.be/docs/api.json).
"""
import logging

import httpx

__all__ = ["CbeClient", "CbeError"]

logger = logging.getLogger(__name__)


class CbeError(Exception):
    """ The register did not answer usably: unreachable, too slow, or an error status. """


class CbeClient:

    base_url = "https://cbeapi.be/api"
    timeout = 10
    # `None` in production, which lets httpx build its own. A test swaps in an
    # `httpx.MockTransport`, rather than patching httpx itself: the request is
    # then built and sent for real, headers and query string included.
    transport = None

    def __init__(self, api_key: str):
        self.api_key = api_key

    async def get_company(self, cbe_number: str) -> dict | None:
        """ The company of that enterprise number, `None` when the register has none. """
        response = await self._get(f"/v1/company/{cbe_number}", allow_not_found=True)
        if response is None:
            return None
        return response["data"]

    async def search_companies(self, name: str) -> list[dict]:
        """ The companies whose name matches.

        The first page only, when the register paginates: its documentation has
        no parameter to ask for another, and a lookup to prefill a contact needs
        the best matches, not all of them.
        """
        response = await self._get("/v1/company/search", params={"name": name})
        return response["data"]

    async def _get(self, path: str, params: dict | None = None, allow_not_found: bool = False) -> dict | None:
        # One client per call rather than one kept open: the calls are rare, and
        # a client outliving its request would carry its pool across event loops.
        async with httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
            timeout=self.timeout,
            transport=self.transport,
        ) as client:
            try:
                response = await client.get(path, params=params)
            except httpx.HTTPError as exc:
                logger.warning("CBE API unreachable on %s: %s", path, exc)
                raise CbeError(str(exc)) from exc

        if allow_not_found and response.status_code == 404:
            return None
        if response.is_error:
            # The body is not echoed to the client: it may tell about our key.
            logger.warning("CBE API answered %s on %s: %s", response.status_code, path, response.text[:500])
            raise CbeError(f"CBE API answered {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise CbeError("CBE API answered something else than JSON") from exc
