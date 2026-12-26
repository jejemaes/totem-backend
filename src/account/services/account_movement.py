from django.db.models import Q, Sum
from django.utils import timezone

from core.services import (
    CreateMixin,
    DeleteMixin,
    Dimension,
    GroupByMixin,
    Measure,
    ReadMixin,
    ServiceBase,
    ServiceValidationError,
    ServiceValidationMultiError,
    UpdateMixin,
    date_dimensions,
    number_measures,
    share_measure,
)
from account.models import AccountMovement
from account.schemas import AccountMovementCreateSchema, AccountMovementUpdateSchema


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
