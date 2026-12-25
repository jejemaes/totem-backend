from collections import defaultdict
from decimal import Decimal

from django.db import connection, models, transaction
from django.db.models import Case, F, Q, Sum, Value, When
from django.utils import timezone

from account.choices import ExpensePaymentStatus, ExpenseStatus, ExpenseType, OcrProvider
from base.choices import CurrencyCode
from base.files.paths import RecordPath
from base.files.storages import PrivateMediaFileSystemStorage
from base.models.mixins import CleanupFileModelMixin, CleanupFileQuerysetMixin
from core.orm.fields import ComputedField, ComputedQuerySetMixin, ULIDField

from .account import amount_field

EXPENSE_NUMBER_PREFIX = "EXP"
# Any constant: the key of the advisory lock serializing the numbering.
EXPENSE_NUMBER_LOCK = 0x455850  # "EXP"


def assign_expense_numbers(expenses):
    """Give the expenses without one the next numbers of the year of their date:
    `EXP/2026/00001`, `EXP/2026/00002`...

    Under a transaction-level advisory lock, so two concurrent creations cannot
    read the same last number; the caller holds a transaction, and the lock is
    released with it. A lock rather than a database sequence: the counter
    restarts every year, and a sequence per year would have to be created on
    the fly. The unique constraint on `number` stays the guard.
    """
    pending = [i for i in expenses if not i.number]
    if not pending:
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [EXPENSE_NUMBER_LOCK])

    by_year = defaultdict(list)
    date_field = Expense._meta.get_field("date")
    for expense in pending:
        # `to_python`: an instance built from input may still hold the string
        # the ORM would only parse on INSERT. A draft may have no date yet: the
        # year of its creation then, since the number never moves once given.
        day = date_field.to_python(expense.date) or timezone.localdate()
        by_year[day.year].append(expense)
    for year, year_expenses in by_year.items():
        prefix = f"{EXPENSE_NUMBER_PREFIX}/{year}/"
        # Zero-padded, so the greatest string is the greatest number.
        last = (
            Expense.objects.filter(number__startswith=prefix)
            .order_by("-number")
            .values_list("number", flat=True)
            .first()
        )
        sequence = int(last.removeprefix(prefix)) if last else 0
        for expense in year_expenses:
            sequence += 1
            expense.number = f"{prefix}{sequence:05d}"


class ExpenseQuerySet(CleanupFileQuerysetMixin, ComputedQuerySetMixin, models.QuerySet):

    def bulk_create(self, objs, *args, **kwargs):
        # Here rather than in the service: the number must be unique whoever
        # creates the expense. Atomic, so the lock lasts until the INSERT.
        with transaction.atomic(using=self.db):
            assign_expense_numbers(objs)
            return super().bulk_create(objs, *args, **kwargs)

    def update(self, **kwargs):
        # See `AccountQuerySet.update`.
        kwargs.setdefault("update_date", timezone.now())
        return super().update(**kwargs)


class Expense(CleanupFileModelMixin, models.Model):
    """An expense: what we owe a supplier (its invoice, a receipt...), booked on one of
    our accounts.

    Paid by the payments of the `payment` app targeting it; this model only reads
    them, through `payments`, the reverse accessor that app declares. A draft may
    be incomplete; confirming it (`done`) books its movement on the account, see
    `ExpenseService.confirm`. The file is
    the original document, set at creation only: `queryset.update()` does not go
    through `FileField.pre_save`, so an update could not store a new one.
    """

    id = ULIDField("ID", primary_key=True)
    number = models.CharField(
        "Number",
        max_length=32,
        editable=False,
        help_text="Internal number, assigned at creation: EXP/<year>/<sequence>.",
    )
    name = models.CharField(
        "Name", max_length=255, null=True, blank=True,
        help_text="A label of the user's own, describing the expense.",
    )
    reference = models.CharField(
        "Reference", max_length=100, null=True, blank=True,
        help_text="The number of the supplier's own invoice or receipt.",
    )
    status = models.CharField(
        "Status",
        max_length=16,
        choices=ExpenseStatus.choices,
        default=ExpenseStatus.DRAFT,
        db_index=True,
        help_text="Changed by the reset, confirm and cancel actions only.",
    )
    type = models.CharField("Type", max_length=16, choices=ExpenseType.choices, default=ExpenseType.INVOICE)
    # Nullable, as the contact, the account and the subtotal: a draft is captured
    # before it is complete; confirming it requires them.
    date = models.DateField("Date", null=True, blank=True, db_index=True)
    due_date = models.DateField("Due Date", null=True, blank=True)
    contact = models.ForeignKey(
        "contact.Contact",
        verbose_name="Contact",
        related_name="expenses",
        null=True,
        blank=True,
        # Not `SET_NULL` as on a movement: an expense without its supplier
        # means nothing.
        on_delete=models.PROTECT,
        help_text="The supplier the expense is owed to.",
    )
    account = models.ForeignKey(
        "account.Account",
        verbose_name="Account",
        related_name="expenses",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        help_text="The account its movement is booked on.",
    )
    category = models.ForeignKey(
        "account.AccountCategory",
        verbose_name="Default Category",
        related_name="expenses",
        null=True,
        blank=True,
        # As on a movement: a deleted category leaves the expense uncategorized.
        on_delete=models.SET_NULL,
        help_text="The category of the movement it books; editable on the movement.",
    )
    description = models.TextField("Description", null=True, blank=True)
    amount_subtotal = models.DecimalField(
        "Subtotal", max_digits=19, decimal_places=2, null=True, blank=True,
        help_text="Total charges and credits before tip and tax, if applicable.",
    )
    # Not nullable, unlike the subtotal: most receipts carry no tax line, and a
    # NULL tax would make the total NULL.
    amount_tax = models.DecimalField(
        "Tax Amount", max_digits=19, decimal_places=2, default=Decimal("0"), help_text="Amount of taxes.",
    )
    # Reads its own row only: a generated column, NULL while the subtotal is.
    amount_total = ComputedField(
        "Total Amount",
        output_field=amount_field(),
        annotation_method=lambda: F("amount_subtotal") + F("amount_tax"),
        depends_on=["amount_subtotal", "amount_tax"],
        stored=True,
        help_text="Subtotal plus taxes.",
    )
    currency_code = models.CharField(
        "Currency", max_length=3, choices=CurrencyCode.choices, default=CurrencyCode.EUR
    )
    file_content = models.FileField(
        "File",
        # Private: served through a signed URL, as `Document.file`.
        storage=PrivateMediaFileSystemStorage(),
        upload_to=RecordPath("file_content"),
        max_length=256,
        null=True,
        blank=True,
        help_text="The original document, a PDF or an image.",
    )
    file_mimetype = models.CharField(
        "File Mimetype", max_length=64, null=True, blank=True, editable=False,
        help_text="Guessed from the name of the uploaded file, for the viewer to pick.",
    )
    # Set by `ExpenseService.upload` only, from the provider's answer: in no write
    # schema. `ocr_data` is that answer untouched, in the provider's own format,
    # so that a field read wrongly can be read again without a new (billed) call.
    ocr_provider = models.CharField(
        "OCR Provider", max_length=16, choices=OcrProvider.choices, null=True, blank=True, editable=False,
        help_text="The OCR service the expense was read by, when created from a scan.",
    )
    ocr_raw_text = models.TextField(
        "OCR Raw Text", null=True, blank=True, editable=False,
        help_text="The text the OCR service read on the file.",
    )
    ocr_data = models.JSONField(
        "OCR Data", null=True, blank=True, editable=False,
        help_text="The raw response of the OCR service.",
    )

    # Stored: listed and filtered by. Only the `done` payments count; a pending
    # one is not money gone yet.
    amount_paid = ComputedField(
        "Amount Paid",
        output_field=amount_field(),
        annotation_method=lambda: Sum(
            "payments__amount", filter=Q(payments__state="done"), default=Decimal("0")
        ),
        depends_on=["payments", "payments__amount", "payments__state"],
        stored=True,
        help_text="Sum of the done payments of the expense.",
    )
    # Both read their own row only: generated columns, recomputed by PostgreSQL
    # in the very UPDATE refreshing `amount_paid`. On the subtotal and the tax,
    # not on `amount_total`: a generated column cannot read another one.
    amount_residual = ComputedField(
        "Amount Due",
        output_field=amount_field(),
        annotation_method=lambda: F("amount_subtotal") + F("amount_tax") - F("amount_paid"),
        depends_on=["amount_subtotal", "amount_tax", "amount_paid"],
        stored=True,
        help_text="Total amount minus the amount paid.",
    )
    payment_status = ComputedField(
        "Payment Status",
        output_field=models.CharField(max_length=16, choices=ExpensePaymentStatus.choices),
        annotation_method=lambda: Case(
            # NULL is the value of a row not refreshed yet: nothing paid.
            When(Q(amount_paid__isnull=True) | Q(amount_paid__lte=0), then=Value(ExpensePaymentStatus.NOT_PAID)),
            When(amount_paid__gte=F("amount_subtotal") + F("amount_tax"), then=Value(ExpensePaymentStatus.PAID)),
            default=Value(ExpensePaymentStatus.PARTIALLY_PAID),
        ),
        depends_on=["amount_subtotal", "amount_tax", "amount_paid"],
        stored=True,
    )

    create_date = models.DateTimeField("Create Date", auto_now_add=True)
    update_date = models.DateTimeField("Update Date", auto_now=True)

    objects = ExpenseQuerySet.as_manager()

    class Meta:
        verbose_name = "Expense"
        verbose_name_plural = "Expenses"
        constraints = [
            # Named rather than `unique=True`, as `Account.code`.
            models.UniqueConstraint(
                fields=["number"],
                name="unique_expense_number",
                violation_error_message="An expense with that number already exists.",
            ),
            models.CheckConstraint(
                condition=Q(amount_total__gt=0),
                name="expense_amount_total_positive",
                violation_error_message="The total amount must be positive.",
            ),
            models.CheckConstraint(
                condition=Q(amount_tax__gte=0),
                name="expense_amount_tax_positive",
                violation_error_message="The tax amount cannot be negative.",
            ),
        ]

    def __str__(self):
        return self.number or "#"

    def save(self, *args, **kwargs):
        # The admin writes through `save()`, not through the QuerySet.
        with transaction.atomic():
            if self._state.adding:
                assign_expense_numbers([self])
            super().save(*args, **kwargs)
