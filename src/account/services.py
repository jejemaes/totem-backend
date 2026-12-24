import mimetypes

from asgiref.sync import sync_to_async
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from ninja import FilterSchema

from base.files.validation import validate_upload

from core.services import (
    CreateMixin,
    DeleteMixin,
    Dimension,
    GroupByMixin,
    Measure,
    ReadMixin,
    ResequenceMixin,
    ServiceBase,
    ServiceValidationError,
    ServiceValidationMultiError,
    UpdateMixin,
    date_dimensions,
    number_measures,
    share_measure,
)
from payment.choices import PaymentDirection, PaymentState, PaymentTargetType
from payment.models import Payment
from payment.services.mixins import PaymentTargetServiceMixin
from account.choices import ExpenseStatus, MovementOriginType
from account.models import (
    Account,
    AccountCategory,
    AccountMovement,
    Budget,
    BudgetLine,
    BudgetPosition,
    Expense,
)
from account.schemas import (
    AccountCategoryCreateSchema,
    AccountCategoryUpdateSchema,
    AccountCreateSchema,
    AccountMovementCreateSchema,
    AccountMovementUpdateSchema,
    AccountUpdateSchema,
    BudgetCreateSchema,
    BudgetLineCreateSchema,
    BudgetLineUpdateSchema,
    BudgetPositionCreateSchema,
    BudgetPositionUpdateSchema,
    BudgetUpdateSchema,
    ExpenseCreateSchema,
    ExpenseUpdateSchema,
)


class AccountService(
    CreateMixin[AccountCreateSchema],
    ReadMixin,
    UpdateMixin[AccountUpdateSchema],
    DeleteMixin,
    ServiceBase[Account],
):
    """Deleting an account with movements is refused by its `PROTECT` foreign key,
    reported as a validation error by `DeleteMixin`: deactivate it instead."""


class AccountCategoryService(
    CreateMixin[AccountCategoryCreateSchema],
    ReadMixin,
    UpdateMixin[AccountCategoryUpdateSchema],
    DeleteMixin,
    ServiceBase[AccountCategory],
):
    pass


class AccountMovementService(
    CreateMixin[AccountMovementCreateSchema],
    ReadMixin,
    GroupByMixin,
    UpdateMixin[AccountMovementUpdateSchema],
    DeleteMixin,
    ServiceBase[AccountMovement],
):
    """Every write here goes stale the stored totals of the accounts concerned,
    which the computed-field context of the write refreshes before it commits.

    Grouped by account, category, contact, origin and period. The amount is signed,
    so its sum is the balance: the debits and the credits are measures of their
    own, as there is no direction column to group by.

    A movement with an origin (`origin_type`) is booked by its document (an
    expense, when confirmed: `ExpenseService.confirm`), which owns its amount,
    date and reference: those are refused here on update, and the movement on
    delete, so the ledger cannot disagree with the document. Correct the
    document instead. The rest -- its name, description, category, contact -- is edited
    as on any movement.
    """

    group_by_dimensions = {
        "account": Dimension("account"),
        "category": Dimension("category"),
        "contact": Dimension("contact"),
        "origin_type": Dimension("origin_type"),
        **date_dimensions("date", ["day", "week", "month", "quarter", "year"]),
    }
    group_by_measures = {
        **number_measures("amount"),
        "debit_sum": Measure(Sum("amount", filter=Q(amount__lt=0)), "amount", label="Debits"),
        "credit_sum": Measure(Sum("amount", filter=Q(amount__gt=0)), "amount", label="Credits"),
        # The share of each category in its period, or in the whole when grouped by
        # category alone.
        **share_measure("amount", exclude=["category"]),
    }

    # What the document a movement was booked from owns.
    ORIGIN_OWNED_FIELDS = ("amount", "date", "reference")

    def validate_data(self, data, instance):
        error = self.ValidationError({})

        if instance is not None and instance.origin_type is not None:
            for name in self.ORIGIN_OWNED_FIELDS:
                if name in data:
                    error.add_message(
                        "This movement was booked from a document: change the document instead.",
                        key=name,
                    )
            if error:
                raise error

        # Also a check constraint, which only reports an unkeyed integrity error.
        if "amount" in data and data["amount"] == 0:
            error.add_message("The amount cannot be zero.", key="amount")

        # Policy, not schema: as a field validator it would sit in the migration.
        # Today in the timezone of the site, not in UTC.
        date = data.get("date")
        if date is not None:
            if date > timezone.localdate():
                error.add_message("The date cannot be in the future.", key="date")

        # Relations arrive resolved, as instances: comparing ids costs no query.
        category = data.get("category")
        if category is not None and category.account_id is not None:
            account_id = data["account"].pk if instance is None else instance.account_id
            if category.account_id != account_id:
                error.add_message(
                    "This category belongs to another account.", key="category"
                )

        if error:
            raise error

    def _delete_preprocess(self, queryset):
        # On the queryset about to be deleted: a single booked movement refuses
        # the whole batch, reported as a `PROTECT` would be.
        if queryset.filter(origin_type__isnull=False).exists():
            raise ServiceValidationMultiError(
                {"__all__": ServiceValidationError(
                    "A movement booked from a document cannot be deleted: change the document instead."
                )},
                code="protected_error",
            )
        return queryset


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


class BudgetService(
    CreateMixin[BudgetCreateSchema],
    ReadMixin,
    UpdateMixin[BudgetUpdateSchema],
    DeleteMixin,
    ServiceBase[Budget],
):

    async def _default_values(self, fields=None):
        """A budget whose user is not given is the acting user's.

        Here rather than on the model, which knows no acting user; and `create`
        fills from it only the fields an input leaves out, so a user explicitly set
        to null stays null. Resolved afterwards through the user service like any
        relation, so it is checked the same way. Without it, a user whose access
        rule only reaches their own budgets could not create one without naming
        themselves.
        """
        values = await super()._default_values(fields)
        if self.user is not None and (fields is None or "user" in fields):
            values["user"] = self.user.pk
        return values


class BudgetPositionService(
    CreateMixin[BudgetPositionCreateSchema],
    ReadMixin,
    GroupByMixin,
    UpdateMixin[BudgetPositionUpdateSchema],
    DeleteMixin,
    ResequenceMixin,
    ServiceBase[BudgetPosition],
):
    """Grouped by category, with the planned and practical totals of the positions.

    A budget has one position per category at most, so within one budget a group
    is one position: the aggregates only add up across budgets.
    """

    group_by_dimensions = {"category": Dimension("category")}
    group_by_measures = {
        **number_measures("total_planned", ["sum", "avg"]),
        **number_measures("total_practical", ["sum", "avg"]),
    }

    def validate_data(self, data, instance):
        # The rule of the movements: a position on a category of another account
        # could never read a practical amount, no movement of the budget's account
        # can carry it.
        category = data.get("category")
        if category is None or category.account_id is None:
            return
        account_id = data["budget"].account_id if instance is None else instance.budget.account_id
        if category.account_id != account_id:
            raise self.ValidationError(
                "This category belongs to another account than the budget's.", key="category"
            )


class BudgetLineService(
    CreateMixin[BudgetLineCreateSchema],
    ReadMixin,
    UpdateMixin[BudgetLineUpdateSchema],
    DeleteMixin,
    ResequenceMixin,
    ServiceBase[BudgetLine],
):
    """`budget` is derived from the position by the QuerySet. It is still part of the
    create schema, so that a caller naming a budget -- the nested API route does --
    gets an error rather than a line silently filed under another one."""

    def validate_data(self, data, instance):
        position = data.get("position")
        if position is None:
            return
        budget_id = data["budget"].pk if instance is None else instance.budget_id
        if position.budget_id != budget_id:
            raise self.ValidationError(
                "This position belongs to another budget.", key="position"
            )
