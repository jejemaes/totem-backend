import typing as t
from typing import List

from ninja import File, FilterSchema, Form, Path, Schema
from ninja.errors import HttpError, ValidationError
from ninja.files import UploadedFile

from authentication.authenticators import ApiKeyAuth, JWTAuth
from core.api import DisplayNameModelControllerMixin, GroupByModelControllerMixin, ModelController, route
from core.services import ServiceValidationMultiError
from payment.api.mixins import PaymentTargetModelControllerMixin
from totem.api import api_v1
from user.security import TokenHasScopePermission, TokenHasScopePermissionModelControllerMixin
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
    ExpenseUploadFormSchema,
)
from account.services import ExpenseService, OcrNotSetUp, OcrProviderError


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

    Its status changes through `/confirm/`, `/reset/` and `/cancel/`, on the
    expenses their body selects -- the filters of the list, at least one -- all or
    nothing, with its `update` scope; see `ExpenseService.confirm`.

    Scanned invoices and receipts are uploaded in bulk through `/upload/`,
    multipart as well: one draft expense per file, read by an OCR provider, with
    its `create` scope; see `ExpenseService.upload`.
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
        "number", "date", "due_date", "amount_subtotal", "amount_tax", "amount_total", "amount_paid",
        "amount_residual", "create_date",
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

    # Status

    # Written in the class body, so registered before `/{id}/` (see
    # `BaseController.add_routes_to`); a POST would not collide anyway.
    @route.post(
        "/confirm/",
        response={204: None},
        permissions=[TokenHasScopePermission(["totem.expense.update"])],
        operation_id="expenseConfirm",
        summary="Confirm Expenses",
        tags=["Expense"],
    )
    async def confirm(self, request, filters: ExpenseFilterSchema):
        """Make the selected draft expenses done, booking their movement."""
        return await self._set_status(request, "confirm", filters)

    @route.post(
        "/reset/",
        response={204: None},
        permissions=[TokenHasScopePermission(["totem.expense.update"])],
        operation_id="expenseReset",
        summary="Reset Expenses to Draft",
        tags=["Expense"],
    )
    async def reset(self, request, filters: ExpenseFilterSchema):
        """Take the selected done expenses back to draft, deleting their movement."""
        return await self._set_status(request, "reset", filters)

    @route.post(
        "/cancel/",
        response={204: None},
        permissions=[TokenHasScopePermission(["totem.expense.update"])],
        operation_id="expenseCancel",
        summary="Cancel Expenses",
        tags=["Expense"],
    )
    async def cancel(self, request, filters: ExpenseFilterSchema):
        """Cancel the selected draft or done expenses, deleting their movement."""
        return await self._set_status(request, "cancel", filters)

    async def _set_status(self, request, action, filters):
        service = request.env.get(self.service)
        try:
            await getattr(service, action)(filters)
        except ServiceValidationMultiError as exc:
            # Keyed by the expense refused, in `ctx.key`; located on the body.
            raise self.service_validation_error_to_api_error(exc, ExpenseSchema, loc_path=["body", "filters"])
        return 204, None

    # Upload, OCR

    @route.post(
        "/upload/",
        response={201: List[ExpenseSchema]},
        permissions=[TokenHasScopePermission(["totem.expense.create"])],
        operation_id="expenseUpload",
        summary="Upload Scanned Expenses",
        tags=["Expense"],
    )
    async def upload(
        self,
        request,
        files: File[List[UploadedFile]],
        form: Form[ExpenseUploadFormSchema],
    ):
        """One draft expense per file part, read by the OCR provider, the form
        fields as defaults; all or nothing, see `ExpenseService.upload`. 503 when
        the provider is not set up, 502 when it failed on a file.

        Under the `create` scope alone, although an unknown supplier is created
        as a contact: a side effect of the scan, not an edit of the contacts."""
        service = request.env.get(self.service)
        try:
            # `mode="json"`: the choice and the pks as the plain values a body
            # carries, which `ocr_validate_defaults` resolves.
            instances = await service.upload(files, form.model_dump(exclude_unset=True, mode="json"))
        except ServiceValidationMultiError as exc:
            # Located as `DocumentController.upload` does: a file under
            # `("file", "files")`, anything else under `("form", <field>)`. The
            # position of the file refused is the `ctx.key`.
            error = self.service_validation_error_to_api_error(
                exc, None, loc_path=[], fields_map={"file_content": "files"}
            )
            for detail in error.errors:
                detail["loc"] = ["file" if detail["loc"][0] == "files" else "form"] + detail["loc"]
            raise error
        except OcrNotSetUp as exc:
            raise HttpError(503, "The OCR service is not set up.") from exc
        except OcrProviderError as exc:
            raise HttpError(502, str(exc)) from exc
        # Refetched, for the same reason as a creation: see
        # `CreateModelControllerMixin.create`.
        pks = [instance.pk for instance in instances]
        queryset = service.apply_query_fields(
            service.get_queryset().filter(pk__in=pks),
            self._response_orm_fields(ExpenseSchema),
        )
        by_pk = {instance.pk: instance async for instance in queryset}
        return 201, [by_pk[pk] for pk in pks]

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
