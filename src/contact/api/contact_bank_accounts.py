from typing import List

from ninja import FilterSchema, Schema

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import ModelController, ResequenceModelControllerMixin
from totem.api import api_v1
from user.security import TokenHasScopePermissionModelControllerMixin
from contact.schemas import (
    ContactBankAccountCreateBodySchema,
    ContactBankAccountFilterSchema,
    ContactBankAccountSchema,
    ContactBankAccountUpdateSchema,
)
from contact.services import ContactBankAccountService


class ContactBankAccountController(
    TokenHasScopePermissionModelControllerMixin, ResequenceModelControllerMixin, ModelController
):
    """Nested under its contact, like the lines under their budget.

    Under the scopes of the contacts rather than scopes of their own: an account
    is part of the contact, and whoever may edit a contact may edit its bank
    details. Two segments past `/contacts/`, so neither `/{id}/` nor the company
    lookup routes take it.
    """

    api = api_v1
    service = ContactBankAccountService

    path_prefix = "/contacts/{contact_id}/bank-accounts/"
    auth = [JWTAuth(), ApiKeyAuth()]
    permission_map = {
        "read": ["totem.contact.read"],
        "create": ["totem.contact.update"],
        "update": ["totem.contact.update"],
        "delete": ["totem.contact.update"],
        # Ranking the accounts of a contact is updating them.
        "resequence": ["totem.contact.update"],
    }

    list_response_schema: Schema = List[ContactBankAccountSchema]
    list_filter_schema: FilterSchema = ContactBankAccountFilterSchema
    list_ordering_fields = ["sequence", "iban"]
    list_ordering_default_fields = ["sequence"]

    retrieve_response_schema: Schema = ContactBankAccountSchema
    create_request_schema = ContactBankAccountCreateBodySchema
    create_response_schema = ContactBankAccountSchema
    update_request_schema = ContactBankAccountUpdateSchema
    update_response_schema = ContactBankAccountSchema
