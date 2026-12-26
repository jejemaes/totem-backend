import asyncio
import mimetypes
import os
import re
import tempfile
from datetime import date
from decimal import Decimal, InvalidOperation

from asgiref.sync import sync_to_async
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja import FilterSchema

from base.choices import CurrencyCode
from base.files.validation import validate_upload
from base.services import ConfigurationParameterService
from contact.models import Contact
from contact.services import ContactService

from core.services import (
    CreateMixin,
    DeleteMixin,
    Dimension,
    GroupByMixin,
    ReadMixin,
    ServiceBase,
    ServiceValidationError,
    ServiceValidationMultiError,
    UpdateMixin,
    date_dimensions,
    number_measures,
)
from payment.choices import PaymentDirection, PaymentState, PaymentTargetType
from payment.models import Payment
from payment.services.mixins import PaymentTargetServiceMixin
from account.choices import ExpenseStatus, ExpenseType, MovementOriginType, OcrProvider
from account.models import AccountMovement, Expense
from account.schemas import ExpenseCreateSchema, ExpenseUpdateSchema


class OcrNotSetUp(Exception):
    """A credential of the OCR provider is missing from the configuration
    parameters (`account/config.py`): the upload is off."""


class OcrProviderError(Exception):
    """The OCR provider did not answer usably for some files: unreachable, too
    slow, or an error status. `indexes` are those of the files concerned."""

    def __init__(self, message, indexes=()):
        super().__init__(message)
        self.indexes = list(indexes)


class ExpenseService(
    PaymentTargetServiceMixin,
    CreateMixin[ExpenseCreateSchema],
    ReadMixin,
    GroupByMixin,
    UpdateMixin[ExpenseUpdateSchema],
    DeleteMixin,
    ServiceBase[Expense],
):
    """`number` is assigned by `ExpenseQuerySet.bulk_create`; `file_mimetype` is
    derived from the uploaded file by `_create_preprocess_values`, as for a
    document. The paid amounts follow the payments targeting the expense.

    An expense is created as a draft, possibly incomplete. `confirm` makes it
    `done` and books its movement on its account; `reset` takes a done one back to
    draft and `cancel` a draft or a done one to cancelled, both deleting that
    movement. A done or cancelled expense keeps what its movement copies
    (`LOCKED_FIELDS`): reset it to change them.

    The payments of an expense are registered, changed and deleted from here
    (`PaymentTargetServiceMixin`), and their rules are those of an expense: paid,
    once done, by outgoing payments in its currency, never beyond what is due.
    They book no movement: the expense booked its own.

    Only a draft or a cancelled expense can be deleted. One with payments is still
    refused by their `PROTECT` foreign key, reported as a validation error.

    `upload` creates draft expenses from scanned files, read by an OCR provider
    (Veryfi): see the "Upload (OCR)" section.
    """

    # A scanned expense can be a large PDF, as a document.
    MAX_UPLOAD_SIZE = 20 * 1024 * 1024

    group_by_dimensions = {
        "account": Dimension("account"),
        "category": Dimension("category"),
        "contact": Dimension("contact"),
        "status": Dimension("status"),
        "type": Dimension("type"),
        "payment_status": Dimension("payment_status"),
        "currency_code": Dimension("currency_code"),
        **date_dimensions("date", ["month", "quarter", "year"]),
    }
    group_by_measures = {
        **number_measures("amount_subtotal", ["sum"]),
        **number_measures("amount_tax", ["sum"]),
        **number_measures("amount_total", ["sum"]),
        **number_measures("amount_paid", ["sum"]),
        **number_measures("amount_residual", ["sum"]),
    }

    # What the movement of a done expense copies, so what it cannot change while
    # done: reset it first. Kept while cancelled too, as it was when cancelled.
    # `number` and `file_content` are in no update schema at all.
    # The total follows the subtotal and the tax.
    LOCKED_FIELDS = (
        "name", "date", "contact", "account", "category", "amount_subtotal", "amount_tax", "currency_code",
    )
    # What a confirmed expense, and its movement, cannot do without. Not the total:
    # NULL exactly when the subtotal is.
    CONFIRM_REQUIRED_FIELDS = ("name", "date", "contact", "account", "amount_subtotal")
    # The target status -> the statuses it is reached from, and the message refusing
    # the others.
    STATUS_TRANSITIONS = {
        ExpenseStatus.DONE: ({ExpenseStatus.DRAFT}, "Only a draft expense can be confirmed."),
        ExpenseStatus.DRAFT: ({ExpenseStatus.DONE}, "Only a confirmed expense can be reset to draft."),
        ExpenseStatus.CANCELLED: (
            {ExpenseStatus.DRAFT, ExpenseStatus.DONE}, "This expense is already cancelled."
        ),
    }

    def validate_data(self, data, instance):
        error = self.ValidationError({})

        if instance is not None and instance.status != ExpenseStatus.DRAFT:
            for name in self.LOCKED_FIELDS:
                if name in data:
                    error.add_message(
                        f"A {instance.status} expense cannot change: reset it to draft first.", key=name
                    )
            if error:
                raise error

        # Also check constraints, which only report an unkeyed integrity error.
        tax = data["amount_tax"] if "amount_tax" in data else (instance.amount_tax if instance is not None else 0)
        if tax is not None and tax < 0:
            error.add_message("The tax amount cannot be negative.", key="amount_tax")
        elif "amount_subtotal" in data or "amount_tax" in data:
            if "amount_subtotal" in data:
                subtotal = data["amount_subtotal"]
            else:
                subtotal = instance.amount_subtotal if instance is not None else None
            if subtotal is not None and subtotal + (tax or 0) <= 0:
                error.add_message("The total amount must be positive.", key="amount_subtotal")

        # Policy, as for a movement: today in the timezone of the site.
        date = data.get("date")
        if date is not None and date > timezone.localdate():
            error.add_message("The date cannot be in the future.", key="date")

        # The rule of the movements its payments book, which take this category:
        # one of another account would be refused there. Checked when either
        # side changes, the other one read from the expense.
        if "category" in data or "account" in data:
            if "category" in data:
                category = data["category"]
            else:
                # Only when the account changes under a category: one query then.
                category = instance.category if instance is not None and instance.category_id else None
            if "account" in data:
                account_id = getattr(data["account"], "pk", None)
            else:
                account_id = instance.account_id if instance is not None else None
            # Without an account yet, a draft takes any category: checked again
            # when the account is set.
            if (
                category is not None
                and category.account_id is not None
                and account_id is not None
                and category.account_id != account_id
            ):
                error.add_message("This category belongs to another account.", key="category")

        upload = data.get("file_content")
        if instance is None and upload is not None:
            try:
                validate_upload(upload, self.MAX_UPLOAD_SIZE, key="file_content")
                # Narrower than the floor of `validate_upload`: what a viewer of
                # expenses can show.
                mimetype = mimetypes.guess_type(upload.name or "")[0] or ""
                if mimetype != "application/pdf" and not mimetype.startswith("image/"):
                    raise self.ValidationError("The file must be a PDF or an image.", key="file_content")
            except self.ValidationError as exc:
                for key, messages in exc.message_dict.items():
                    error.add_message(messages, key=key)

        if error:
            raise error

    # Payments

    payment_target_type = PaymentTargetType.EXPENSE
    payment_target_field = "expense"

    @classmethod
    def _payment_default_values(cls, target):
        # An expense: we pay it, in its currency, to its supplier.
        return {
            "direction": PaymentDirection.OUTGOING,
            "currency_code": target.currency_code,
            "contact": target.contact_id,
        }

    @classmethod
    def _payment_validate(cls, target, values, instance):
        # Registering, changing and cancelling alike: a draft is not owed yet, and
        # a cancelled one no longer is.
        if target.status != ExpenseStatus.DONE:
            raise cls.ValidationError("Only a confirmed expense can be paid.")
        error = cls.ValidationError({})
        if values["direction"] != PaymentDirection.OUTGOING:
            error.add_message("An expense is paid by an outgoing payment.", key="direction")
        if values["currency_code"] != target.currency_code:
            error.add_message(
                f"The expense is in {target.currency_code}, the payment in {values['currency_code']}.",
                key="currency_code",
            )
        # A done payment cannot pay more than what is due. Its own share, if it
        # already counted towards the expense, is due again once rewritten.
        amount = values["amount"]
        if values["state"] == PaymentState.DONE and amount is not None and target.amount_residual is not None:
            due = target.amount_residual
            if (
                instance is not None
                and instance.state == PaymentState.DONE
                and instance.expense_id == target.pk
            ):
                due += instance.amount
            if amount > due:
                error.add_message(f"The amount exceeds what is due on the expense ({due}).", key="amount")
        if error:
            raise error

    @classmethod
    def _payment_movement_values(cls, target, payment):
        # None: the expense booked its own movement when confirmed (see
        # `confirm`); a payment only settles it. A movement per payment as well
        # would count the expense twice on its account.
        return None

    def _create_preprocess_values(self, internal_data):
        for values in internal_data:
            upload = values.get("file_content")
            if upload is not None:
                # From the filename, as `validate_upload` checked it.
                values["file_mimetype"] = mimetypes.guess_type(upload.name or "")[0]
        return internal_data

    def _delete_preprocess(self, queryset):
        # Reported as a `PROTECT` would be, as `PaymentService._delete_preprocess`:
        # a done expense has its movement booked.
        if queryset.filter(status=ExpenseStatus.DONE).exists():
            raise ServiceValidationMultiError(
                {"__all__": ServiceValidationError(
                    "Only a draft or a cancelled expense can be deleted: reset or cancel it first."
                )},
                code="protected_error",
            )
        return queryset

    # Status

    async def confirm(self, filters) -> int:
        """Make the draft expenses `filters` selects `done`, booking the movement of
        each. All or nothing: refused if one is not a draft, or misses one of
        `CONFIRM_REQUIRED_FIELDS`. Returns the count confirmed."""
        return await self._set_status(filters, ExpenseStatus.DONE)

    async def reset(self, filters) -> int:
        """Take the done expenses `filters` selects back to draft, deleting their
        movement. Refused if one is not done, or still has a payment not
        cancelled: once a draft, its amount could drop under what was paid.
        Returns the count reset."""
        return await self._set_status(filters, ExpenseStatus.DRAFT)

    async def cancel(self, filters) -> int:
        """Cancel the draft or done expenses `filters` selects, deleting the
        movement of the done ones. Refused if one still has a payment not
        cancelled: cancel those first. Returns the count cancelled."""
        return await self._set_status(filters, ExpenseStatus.CANCELLED)

    async def _set_status(self, filters, status) -> int:
        # An empty selection would be every expense: never what a client meant by
        # confirming or cancelling "these".
        expression = filters.get_filter_expression() if isinstance(filters, FilterSchema) else filters
        if not expression:
            raise ServiceValidationMultiError(
                {"__all__": ServiceValidationError("Select the expenses with at least one filter.")},
                code="invalid_filters",
            )
        # Changing the status is updating the expense.
        queryset = await self.apply_access_rules(self.get_queryset(), "update")
        queryset = self._apply_filters(queryset, filters)
        return await sync_to_async(self._set_status_atomic, thread_sensitive=True)(queryset, status)

    def _set_status_atomic(self, queryset, status) -> int:
        allowed, message = self.STATUS_TRANSITIONS[status]
        with transaction.atomic(), self.env.computed_refresh() as computed:
            # Locked: a concurrent payment or transition must see the new status.
            # `of`: an access rule may join a nullable relation, which cannot be
            # locked.
            expenses = list(queryset.select_for_update(of=("self",)).order_by("pk"))
            pks = [expense.pk for expense in expenses]
            paid = set()
            if status != ExpenseStatus.DONE:
                paid = set(
                    Payment.objects.filter(expense__in=pks)
                    .exclude(state=PaymentState.CANCELLED)
                    .values_list("expense_id", flat=True)
                )

            error = ServiceValidationMultiError({}, code="invalid_status")
            for expense in expenses:
                expense_error = self.ValidationError({})
                if expense.status not in allowed:
                    expense_error.add_message(message)
                elif status == ExpenseStatus.DONE:
                    for name in self.CONFIRM_REQUIRED_FIELDS:
                        if getattr(expense, Expense._meta.get_field(name).attname) in (None, ""):
                            expense_error.add_message("Required to confirm the expense.", key=name)
                if expense.pk in paid:
                    expense_error.add_message("Cancel the payments of the expense first.")
                if expense_error:
                    error.add_error(expense.pk, expense_error)
            if error:
                raise error
            if not pks:
                return 0

            was_done = [expense.pk for expense in expenses if expense.status == ExpenseStatus.DONE]
            if was_done:
                # Around `AccountMovementService`, which refuses to delete a booked
                # movement: the expense owns it.
                movements = AccountMovement.objects.filter(
                    expense__in=was_done, origin_type=MovementOriginType.EXPENSE
                )
                computed.deleted(movements)
                movements.delete()

            Expense.objects.filter(pk__in=pks).update(status=status)
            computed.modified(Expense, pks, {"status"})

            if status == ExpenseStatus.DONE:
                # As `PaymentService._sync_account_movements`: derived data, booked
                # whatever movement scopes the acting user holds.
                movements = AccountMovement.objects.bulk_create(
                    [AccountMovement(**self._movement_values(expense)) for expense in expenses]
                )
                computed.created(movements)
        return len(pks)

    @staticmethod
    def _movement_values(expense):
        """The movement a done expense books: a debit of its total."""
        return {
            "account_id": expense.account_id,
            "amount": -expense.amount_total,
            "date": expense.date,
            "name": f"{expense.number} - {expense.name}",
            "reference": expense.number,
            "contact_id": expense.contact_id,
            # The default: the movement's own once booked.
            "category_id": expense.category_id,
            "origin_type": MovementOriginType.EXPENSE,
            "expense_id": expense.pk,
        }

    # Upload (OCR)
    #
    # One draft expense per scanned file, from what the OCR provider read on it,
    # completed by defaults the caller gives. All or nothing: invalid defaults, a
    # refused file, a provider failure or a refused creation leave nothing behind
    # -- no expense, no contact.
    #
    # What the provider read is best effort: a value a draft could not hold (a
    # future date, an unknown currency, a total of zero) is DROPPED rather than
    # failing the batch. The draft is then completed by hand before its confirm,
    # and `ocr_raw_text` / `ocr_data` keep what was read.

    # A batch is one request, held open while every file is read.
    OCR_MAX_FILES = 20
    # Files read at once: the provider allows 60 requests a second, a worker
    # holding many threads for one request is the tighter limit.
    OCR_CONCURRENCY = 4
    # What a caller may preset; anything else comes from the file.
    OCR_DEFAULT_FIELDS = ("type", "account", "category")
    # Within `max_digits=19, decimal_places=2`: a misread amount beyond would be
    # a database error.
    OCR_MAX_AMOUNT = Decimal("1e15")

    async def upload(self, files, defaults: dict) -> list:
        """Create one draft expense per file in `files`, from what the OCR
        provider read on it. `defaults` holds the fields of `OCR_DEFAULT_FIELDS`,
        as pks: they fill what the file does not tell.

        The files and the defaults are checked BEFORE any call: a call that fails
        afterwards may still be billed. A supplier read on a file and not found in
        the contacts is created, in the transaction of the expenses -- created
        while preparing, outside of it, a later failure would leave it behind.
        """
        internal_defaults = await self.ocr_validate_defaults(defaults)
        self._ocr_validate_files(files)
        extracted = await self.ocr_process(files)
        internal_data, new_contacts = await self.ocr_prepare_data(files, extracted, internal_defaults)
        contact_service = self.env.get(ContactService)
        scoped_queryset = await self.apply_access_rules(self.get_queryset(), "create")
        contact_scoped_queryset = await contact_service.apply_access_rules(
            contact_service.get_queryset(), "create"
        )
        return await sync_to_async(self._ocr_create, thread_sensitive=True)(
            internal_data, new_contacts, scoped_queryset, contact_scoped_queryset
        )

    async def ocr_validate_defaults(self, defaults: dict) -> dict:
        """The defaults of an upload as internal values: the relations resolved
        through their services, so an unknown or unreadable account is refused on
        its key, then the rules of `validate_data` (a category of another
        account). Errors under the index `0`, code `ocr_invalid_defaults`."""
        values = {
            name: defaults[name] for name in self.OCR_DEFAULT_FIELDS if defaults.get(name) is not None
        }
        try:
            [internal_values] = await self.to_internal_values([values])
        except ServiceValidationMultiError as exc:
            raise ServiceValidationMultiError(exc.errors, code="ocr_invalid_defaults") from exc
        try:
            self.validate_data(internal_values, None)
        except ServiceValidationError as exc:
            raise ServiceValidationMultiError({0: exc}, code="ocr_invalid_defaults") from exc
        return internal_values

    def _ocr_validate_files(self, files) -> None:
        """At least one file, at most `OCR_MAX_FILES`, each one a PDF or an image
        within `MAX_UPLOAD_SIZE` -- the check of a creation, through
        `validate_data`. Errors keyed by the index of the file, code
        `ocr_invalid_files`."""
        if not files or len(files) > self.OCR_MAX_FILES:
            raise ServiceValidationMultiError(
                {"__all__": ServiceValidationError(f"Upload between 1 and {self.OCR_MAX_FILES} files.")},
                code="ocr_invalid_files",
            )
        error = ServiceValidationMultiError({}, code="ocr_invalid_files")
        for index, upload in enumerate(files):
            try:
                self.validate_data({"file_content": upload}, None)
            except ServiceValidationError as exc:
                error.add_error(index, exc)
        if error:
            raise error

    async def ocr_process(self, files) -> list[dict]:
        """Read every file with the OCR provider -- Veryfi, the only one for now.
        One normalised dict per file, in order: see
        `_ocr_veryfi_postprocess_response` for its keys. Raises `OcrNotSetUp`
        without credentials, `OcrProviderError` once every file was tried."""
        client = await self._ocr_veryfi_client()
        responses = await self._ocr_veryfi_process(client, files)
        return [self._ocr_veryfi_postprocess_response(response) for response in responses]

    async def _ocr_veryfi_client(self):
        """The Veryfi client, from the three configuration parameters of
        `account/config.py`. The SDK is imported here, not at the top: only an
        upload needs it.

        No `username`: the key is a client-scoped one (`vrfk_...`), which the SDK
        sends as `Authorization: Bearer <key>` from 5.3.0 on. Before, every key
        went out as the legacy `apikey <username>:<key>`, which Veryfi answers
        with a 401 for such a key -- whatever the username."""
        params = await self.env.get(ConfigurationParameterService).read_values([
            "account_ocr_veryfi_client_id",
            "account_ocr_veryfi_client_secret",
            "account_ocr_veryfi_api_key",
        ])
        if not all(params.values()):
            raise OcrNotSetUp()
        from veryfi import Client  # pylint: disable=import-outside-toplevel

        return Client(
            client_id=params["account_ocr_veryfi_client_id"],
            client_secret=params["account_ocr_veryfi_client_secret"],
            api_key=params["account_ocr_veryfi_api_key"],
        )

    async def _ocr_veryfi_process(self, client, files) -> list[dict]:
        """The raw Veryfi responses, in the order of `files`. The SDK is
        synchronous (`requests`): each call runs in a thread of its own, at most
        `OCR_CONCURRENCY` at once. Every file is tried before failing, so the
        error names all those that failed, not the first one only."""
        semaphore = asyncio.Semaphore(self.OCR_CONCURRENCY)
        do_request = sync_to_async(self._ocr_veryfi_do_request, thread_sensitive=False)

        async def read(upload):
            async with semaphore:
                return await do_request(client, upload)

        results = await asyncio.gather(*(read(upload) for upload in files), return_exceptions=True)
        failed = {index: result for index, result in enumerate(results) if isinstance(result, BaseException)}
        for result in failed.values():
            # A bug of ours, not an answer of the provider: raised as it is.
            if not isinstance(result, OcrProviderError):
                raise result
        if failed:
            first = next(iter(failed.values()))
            raise OcrProviderError(str(first), indexes=sorted(failed))
        return results

    def _ocr_veryfi_do_request(self, client, upload) -> dict:
        """One file read by Veryfi: its raw response.

        Through a temporary file: `process_document` takes a PATH, nothing else
        (the SDK has no call taking bytes, but a private one). The extension is
        kept, since Veryfi tells the type of the file from its name. The upload is
        rewound afterwards: the storage reads it again when the expense is saved.
        `delete_after_processing`: the file is stored here, Veryfi need not keep a
        copy. `parse_address`: the supplier's address, split, for its contact.
        """
        # Imported here like the client: only an upload needs them.
        import requests  # pylint: disable=import-outside-toplevel
        from veryfi.errors import VeryfiClientError  # pylint: disable=import-outside-toplevel

        suffix = os.path.splitext(upload.name or "")[1]
        with tempfile.NamedTemporaryFile(suffix=suffix) as copy:
            for chunk in upload.chunks():
                copy.write(chunk)
            copy.flush()
            upload.seek(0)
            try:
                return client.process_document(copy.name, delete_after_processing=True, parse_address=True)
            except (VeryfiClientError, requests.RequestException) as exc:
                raise OcrProviderError(f"The OCR service could not read {upload.name}: {exc}") from exc

    @classmethod
    def _ocr_veryfi_postprocess_response(cls, response: dict) -> dict:
        """A raw Veryfi response, normalised: the provider-neutral dict
        `ocr_prepare_data` reads. Pure, no I/O.

            provider        OcrProvider.VERYFI
            type            "invoice" | "receipt" | None, from `document_type`
            name            the supplier's name, for the expense's
            reference       the supplier's number for the document (`invoice_number`)
            date, due_date  `date` | None
            currency_code   upper case, unchecked: see `_ocr_sanitize_values`
            amount_total, amount_subtotal, amount_tax   `Decimal` | None
            vendor          {name, vat, number, street, zip, city, country_code}
            raw_text        `ocr_text`
            raw             the response, untouched
        """
        value = cls._ocr_veryfi_value
        vendor = value(response.get("vendor")) or {}
        address = value(vendor.get("parsed_address")) or {}
        document_type = value(response.get("document_type"))
        currency = value(response.get("currency_code"))
        country = value(address.get("country_alpha_2")) or value(address.get("country_code"))
        return {
            "provider": OcrProvider.VERYFI,
            "type": document_type if document_type in ExpenseType.values else None,
            "name": cls._ocr_text(value(vendor.get("name"))),
            "reference": cls._ocr_text(value(response.get("invoice_number"))),
            "date": cls._ocr_parse_date(value(response.get("date"))),
            "due_date": cls._ocr_parse_date(value(response.get("due_date"))),
            "currency_code": currency.strip().upper() if isinstance(currency, str) and currency.strip() else None,
            "amount_total": cls._ocr_parse_amount(value(response.get("total"))),
            "amount_subtotal": cls._ocr_parse_amount(value(response.get("subtotal"))),
            "amount_tax": cls._ocr_parse_amount(value(response.get("tax"))),
            "vendor": {
                "name": cls._ocr_text(value(vendor.get("name"))),
                "vat": cls._ocr_text(value(vendor.get("vat_number"))),
                "number": cls._ocr_text(value(address.get("house_number"))),
                "street": cls._ocr_text(value(address.get("road")) or value(address.get("street_address"))),
                "zip": cls._ocr_text(value(address.get("postcode"))),
                "city": cls._ocr_text(value(address.get("city"))),
                "country_code": country.strip().upper() if isinstance(country, str) and country.strip() else None,
            },
            "raw_text": value(response.get("ocr_text")) or None,
            "raw": response,
        }

    @staticmethod
    def _ocr_veryfi_value(field):
        """A field of a Veryfi response: plain (`29.53`) or, on a detailed
        response, wrapped with its scores (`{"value": 29.53, "score": ...}`)
        depending on the account."""
        if isinstance(field, dict) and "value" in field:
            return field["value"]
        return field

    @staticmethod
    def _ocr_text(raw) -> str | None:
        """A text read by the OCR, stripped; `None` for nothing."""
        if raw is None:
            return None
        text = str(raw).strip()
        return text or None

    @staticmethod
    def _ocr_parse_date(raw) -> date | None:
        """`2022-05-24 13:10:00`, ISO or not: the calendar day, `None` when
        unreadable."""
        if not isinstance(raw, str) or len(raw) < 10:
            return None
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None

    @classmethod
    def _ocr_parse_amount(cls, raw) -> Decimal | None:
        """An amount, to the cent; `None` when unreadable or beyond what the
        columns hold. Through `str`: a float would carry its binary error."""
        if raw is None or isinstance(raw, bool):
            return None
        try:
            amount = Decimal(str(raw)).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            return None
        if not amount.is_finite() or abs(amount) >= cls.OCR_MAX_AMOUNT:
            return None
        return amount

    async def ocr_prepare_data(self, files, extracted: list[dict], internal_defaults: dict) -> tuple[list, dict]:
        """The internal values of each expense to create, and the contacts to
        create first, keyed by `_ocr_contact_key`. An expense whose supplier is
        to be created holds that key under `contact` until `_ocr_create` swaps
        in the record."""
        contacts, new_contacts = await self._ocr_resolve_contacts([item["vendor"] for item in extracted])
        internal_data = [
            self._ocr_sanitize_values(self._ocr_convert_data(upload, item, internal_defaults, contact))
            for upload, item, contact in zip(files, extracted, contacts)
        ]
        return internal_data, new_contacts

    async def _ocr_resolve_contacts(self, vendors: list[dict]) -> tuple[list, dict]:
        """The supplier of each file: a `Contact` found, the key of a contact to
        create, or `None` when no name was read.

        Among the companies the acting user can read, in two queries for the
        whole batch: by VAT number first, compared compact (`BE0123456789`, the
        form the CBE lookup stores), then by name, case-insensitive. A supplier
        found by neither becomes a company to create, once per key: two receipts
        of the same shop make one contact.
        """
        contact_service = self.env.get(ContactService)
        companies = (await contact_service.apply_access_rules(contact_service.get_queryset(), "read")).filter(
            is_company=True
        )
        vats = {self._ocr_compact_vat(vendor["vat"]) for vendor in vendors} - {None}
        names = {vendor["name"].lower() for vendor in vendors if vendor["name"]}

        by_vat, by_name = {}, {}
        if vats:
            async for contact in companies.filter(vat__in=vats).order_by("pk"):
                by_vat.setdefault(contact.vat, contact)
        if names:
            name_filter = Q()
            for name in names:
                name_filter |= Q(name__iexact=name)
            async for contact in companies.filter(name_filter).order_by("pk"):
                by_name.setdefault(contact.name.lower(), contact)

        countries = await contact_service._resolve_relation(  # pylint: disable=protected-access
            Contact._meta.get_field("country"),
            {vendor["country_code"] for vendor in vendors if vendor["country_code"]},
        )

        result, new_contacts = [], {}
        for vendor in vendors:
            vat = self._ocr_compact_vat(vendor["vat"])
            if not vendor["name"]:
                result.append(None)
            elif vat in by_vat:
                result.append(by_vat[vat])
            elif vendor["name"].lower() in by_name:
                result.append(by_name[vendor["name"].lower()])
            else:
                key = self._ocr_contact_key(vendor)
                new_contacts.setdefault(key, self._ocr_contact_values(vendor, vat, countries))
                result.append(key)
        return result, new_contacts

    @staticmethod
    def _ocr_compact_vat(vat: str | None) -> str | None:
        """A VAT number without its separators, upper case; `None` when it would
        not fit the column."""
        if not vat:
            return None
        compact = re.sub(r"[^0-9A-Za-z]", "", vat).upper()
        return compact if 0 < len(compact) <= Contact._meta.get_field("vat").max_length else None

    @classmethod
    def _ocr_contact_key(cls, vendor: dict) -> str:
        """What tells two suppliers apart within a batch: the VAT number, else the
        name."""
        vat = cls._ocr_compact_vat(vendor["vat"])
        return f"vat:{vat}" if vat else f"name:{vendor['name'].lower()}"

    @classmethod
    def _ocr_contact_values(cls, vendor: dict, vat: str | None, countries: dict) -> dict:
        """The internal values of a company to create from a supplier read on a
        file. Truncated to the columns, and a country unknown here left out
        rather than failing the batch."""
        values = {
            "is_company": True,
            "name": vendor["name"][:Contact._meta.get_field("name").max_length],
            "vat": vat,
            "country": countries.get(vendor["country_code"]),
        }
        for name in ("number", "street", "zip", "city"):
            if vendor[name]:
                values[name] = vendor[name][:Contact._meta.get_field(name).max_length]
        return {name: value for name, value in values.items() if value is not None}

    def _ocr_convert_data(self, upload, extracted: dict, internal_defaults: dict, contact) -> dict:
        """The internal values of one expense: what was read, the defaults filling
        what was not -- the type; the account and the category come from the
        defaults only.

        The subtotal is the total minus the tax when a total was read, so that the
        stored total is what was paid, tip included (the model's subtotal is
        "before tip and tax", and has no tip to add). The name is the supplier's,
        else the name of the file.
        """
        values = dict(internal_defaults)
        for name in ("type", "reference", "date", "due_date", "currency_code"):
            if extracted[name] is not None:
                values[name] = extracted[name]
        tax = extracted["amount_tax"]
        if extracted["amount_total"] is not None:
            subtotal = extracted["amount_total"] - (tax or 0)
        else:
            subtotal = extracted["amount_subtotal"]
        if subtotal is not None:
            values["amount_subtotal"] = subtotal
        if tax is not None:
            values["amount_tax"] = tax
        values["name"] = extracted["name"] or os.path.splitext(os.path.basename(upload.name or ""))[0] or None
        if contact is not None:
            values["contact"] = contact
        values.update(
            file_content=upload,
            ocr_provider=extracted["provider"],
            ocr_raw_text=extracted["raw_text"],
            ocr_data=extracted["raw"],
        )
        return values

    def _ocr_sanitize_values(self, values: dict) -> dict:
        """Drop what a draft would refuse, rather than failing the batch on a
        misread: a future date, a due date before the date, a currency unknown
        here (with the amounts, which would read as another currency's), a
        negative tax, a total of zero or less. Truncate the texts to their
        columns. Never raises."""
        day = values.get("date")
        if day is not None and day > timezone.localdate():
            values.pop("date")
        if values.get("due_date") is not None and values.get("date") is not None:
            if values["due_date"] < values["date"]:
                values.pop("due_date")
        currency = values.get("currency_code")
        if currency is not None and currency not in CurrencyCode.values:
            for name in ("currency_code", "amount_subtotal", "amount_tax"):
                values.pop(name, None)
        tax = values.get("amount_tax")
        if tax is not None and tax < 0:
            values.pop("amount_tax")
            tax = None
        subtotal = values.get("amount_subtotal")
        if subtotal is not None and subtotal + (tax or 0) <= 0:
            values.pop("amount_subtotal")
            values.pop("amount_tax", None)
        for name in ("name", "reference"):
            if values.get(name):
                values[name] = values[name][:self.model._meta.get_field(name).max_length]
        return values

    def _ocr_create(self, internal_data, new_contacts, scoped_queryset, contact_scoped_queryset) -> list:
        """The contacts, then the expenses, in ONE transaction: a refused expense
        rolls its new supplier back too. Through `_create_atomic` on both
        services, the path of any creation -- their `validate_data`, the
        numbering, `file_mimetype`, the computed fields."""
        with transaction.atomic():
            if new_contacts:
                keys = list(new_contacts)
                try:
                    created = self.env.get(ContactService)._create_atomic(  # pylint: disable=protected-access
                        [new_contacts[key] for key in keys], contact_scoped_queryset
                    )
                except ServiceValidationMultiError as exc:
                    raise self._ocr_contact_error(exc, keys, internal_data) from exc
                by_key = dict(zip(keys, created))
                for values in internal_data:
                    if isinstance(values.get("contact"), str):
                        values["contact"] = by_key[values["contact"]]
            return self._create_atomic(internal_data, scoped_queryset)

    @staticmethod
    def _ocr_contact_error(exc, keys, internal_data) -> ServiceValidationMultiError:
        """A refused supplier, reported on the files that read it, under
        `contact`: the caller sent files, not contacts."""
        error = ServiceValidationMultiError({}, code="creation_invalid_data")
        for contact_index, suberror in exc.errors.items():
            key = keys[contact_index] if isinstance(contact_index, int) else None
            messages = [
                message
                for field_messages in suberror.message_dict.values()
                for message in field_messages
            ]
            for index, values in enumerate(internal_data):
                if key is None or values.get("contact") == key:
                    error.add_error(index, ServiceValidationError(
                        f"The supplier read on this file could not be created: {' '.join(messages)}",
                        key="contact",
                    ))
        return error
