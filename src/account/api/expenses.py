import typing as t
from typing import List

from ninja import File, FilterSchema, Form, Path, Schema
from ninja.errors import ValidationError
from ninja.files import UploadedFile

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import DisplayNameModelControllerMixin, GroupByModelControllerMixin, ModelController
from payment.api.mixins import PaymentTargetModelControllerMixin
from totem.api import api_v1
from user.security import TokenHasScopePermissionModelControllerMixin
from account.schemas import (
    ExpenseCreateFormSchema,
    ExpenseCreateSchema,
    ExpenseDisplayNameSchema,
    ExpenseFilterSchema,
    ExpensePaymentCreateSchema,
    ExpensePaymentSchema,
    ExpensePaymentUpdateSchema,
    ExpenseSchema,
    ExpenseUpdateSchema,
)
from account.services import ExpenseService


class ExpenseController(
    TokenHasScopePermissionModelControllerMixin,
    DisplayNameModelControllerMixin,
    GroupByModelControllerMixin,
    PaymentTargetModelControllerMixin,
    ModelController,
):
    """The creation is `multipart/form-data`, as for a document: the form fields
    of `ExpenseCreateFormSchema` plus an optional `file_content` part. The update
    is JSON: the file cannot change.

    The payments of an expense are listed under it, `/{id}/payments/`, with its
    `read` scope; registered, changed and deleted there with its `update` scope,
    since paying an expense changes it.
    """

    api = api_v1
    service = ExpenseService

    path_prefix = "/accounting/expenses/"
    auth = [JWTAuth(), ApiKeyAuth()]
    permission_map = {
        "read": ["totem.expense.read"],
        "create": ["totem.expense.create"],
        "update": ["totem.expense.update"],
        "delete": ["totem.expense.delete"],
        "display_name": ["totem.expense.read"],
        "group_by": ["totem.expense.read"],
        "payment_read": ["totem.expense.read"],
        "payment": ["totem.expense.update"],
    }

    list_response_schema: Schema = List[ExpenseSchema]
    list_filter_schema: FilterSchema = ExpenseFilterSchema
    # The paid amounts are stored columns, so they can be ordered by.
    list_ordering_fields = [
        "number", "date", "due_date", "amount_total", "amount_paid", "amount_residual", "create_date",
    ]
    list_ordering_default_fields = ["-date", "-number"]

    retrieve_response_schema: Schema = ExpenseSchema
    # Kept declared although the create body is replaced below; see
    # `DocumentController`.
    create_request_schema = ExpenseCreateSchema
    create_response_schema = ExpenseSchema
    update_request_schema = ExpenseUpdateSchema
    update_response_schema = ExpenseSchema
    display_name_response_schema = ExpenseDisplayNameSchema
    payment_create_request_schema = ExpensePaymentCreateSchema
    payment_update_request_schema = ExpensePaymentUpdateSchema
    payment_response_schema = ExpensePaymentSchema

    # Create, multipart

    @classmethod
    def _annotate_create_view_function(cls, view_func, path):
        """The form fields and the file, each a parameter of its own; see
        `DocumentController._annotate_create_view_function`."""
        annotations = t.cast(t.Any, view_func).__annotations__
        annotations["path_parameters"] = t.Annotated[
            cls._get_default_path_schema(path, view_func),
            Path(default=None, include_in_schema=False),
        ]
        annotations["request_body"] = t.Annotated[ExpenseCreateFormSchema, Form()]
        annotations["file_content"] = t.Annotated[t.Optional[UploadedFile], File(None)]
        return view_func

    async def create(self, request, path_parameters, request_body, file_content=None):
        values = {name: getattr(request_body, name) for name in request_body.model_fields_set}
        request_body = ExpenseCreateSchema(**values, file_content=file_content)
        try:
            return await super().create(request, path_parameters, request_body)
        except ValidationError as error:
            # Located for a JSON body by the generic route: moved where ninja puts
            # its own errors on a multipart request, as `DocumentController.create`.
            for detail in error.errors:
                detail["loc"] = detail["loc"][2:]
                detail["loc"] = ["file" if detail["loc"][0] == "file_content" else "form"] + detail["loc"]
            raise error
