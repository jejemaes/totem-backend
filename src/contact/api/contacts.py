from typing import List

from ninja import FilterSchema, Path, Query, Schema
from ninja.errors import HttpError

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import DisplayNameModelControllerMixin, ModelController, route
from totem.api import api_v1
from user.security import TokenHasScopePermission, TokenHasScopePermissionModelControllerMixin
from contact.cbe import CbeError
from contact.schemas import (
    CompanySearchQuery,
    CompanyVatPathParam,
    ContactCreateSchema,
    ContactDisplayNameSchema,
    ContactFilterSchema,
    ContactSchema,
    ContactUpdateSchema,
)
from contact.services import CompanyLookupService, CompanyRegistryNotSetUp, ContactService


class ContactController(
    TokenHasScopePermissionModelControllerMixin, DisplayNameModelControllerMixin, ModelController
):
    api = api_v1
    service = ContactService

    path_prefix = "/contacts/"
    auth = [JWTAuth(), ApiKeyAuth()]
    permission_map = {
        "read": ["totem.contact.read"],
        "create": ["totem.contact.create"],
        "update": ["totem.contact.update"],
        "delete": ["totem.contact.delete"],
        "display_name": ["totem.contact.read"],
    }

    list_response_schema: Schema = List[ContactSchema]
    list_filter_schema: FilterSchema = ContactFilterSchema
    # Direct model fields only: `queryset_order_by_fields` resolves each one with
    # `model._meta.get_field()`, which a related lookup would not survive.
    list_ordering_fields = [
        "display_name",
        "is_company",
        "last_name",
        "first_name",
        "email",
        "city",
        "zip",
        "birth_date",
        "create_date",
        "update_date",
    ]
    # Not by last name: a company has none, they would all sort last.
    list_ordering_default_fields = ["display_name"]

    retrieve_response_schema: Schema = ContactSchema
    create_request_schema = ContactCreateSchema
    create_response_schema = ContactSchema
    update_request_schema = ContactUpdateSchema
    update_response_schema = ContactSchema
    display_name_response_schema = ContactDisplayNameSchema

    # Company lookup in the CBE register. Two segments past the prefix, so
    # `/{id}/` -- one segment -- never takes them. Under the create scope: the
    # lookup only serves to prefill a new contact.

    @route.get(
        "/company/vat/{vat}/",
        response=List[ContactSchema],
        permissions=[TokenHasScopePermission(["totem.contact.create"])],
        operation_id="contactCompanyLookupByVat",
        summary="Look a Company up by VAT Number",
        tags=["Contact"],
    )
    async def company_lookup_by_vat(self, request, path: Path[CompanyVatPathParam]):
        return await self._company_lookup(request.env.get(CompanyLookupService).by_vat(path.vat))

    @route.get(
        "/company/name/",
        response=List[ContactSchema],
        permissions=[TokenHasScopePermission(["totem.contact.create"])],
        operation_id="contactCompanyLookupByName",
        summary="Look Companies up by Name",
        tags=["Contact"],
    )
    async def company_lookup_by_name(self, request, query: Query[CompanySearchQuery]):
        return await self._company_lookup(request.env.get(CompanyLookupService).by_name(query.search))

    async def _company_lookup(self, lookup):
        try:
            return await lookup
        except CompanyRegistryNotSetUp as exc:
            raise HttpError(503, "The VAT API is not set up.") from exc
        except CbeError as exc:
            raise HttpError(502, "The company register is unreachable.") from exc
