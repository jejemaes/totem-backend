from django.db import models


class ExpenseStatus(models.TextChoices):
    """Where an expense stands: a draft may be incomplete and counts nowhere; a
    done one is booked on its account and may be paid; a cancelled one is
    neither."""

    DRAFT = "draft", "Draft"
    DONE = "done", "Done"
    CANCELLED = "cancelled", "Cancelled"


class ExpenseType(models.TextChoices):
    INVOICE = "invoice", "Invoice"
    RECEIPT = "receipt", "Receipt"


class ExpensePaymentStatus(models.TextChoices):
    NOT_PAID = "not_paid", "Not Paid"
    PARTIALLY_PAID = "partially_paid", "Partially Paid"
    PAID = "paid", "Paid"


class OcrProvider(models.TextChoices):
    """The OCR service an expense was read by, when it was created from a scan
    (`ExpenseService.upload`). One value per provider: `ocr_data` is in its own
    format."""

    VERYFI = "veryfi", "Veryfi"


class MovementOriginType(models.TextChoices):
    """The kind of document a movement was booked from. One foreign key per kind
    on `AccountMovement`, which the `account_movement_origin` constraint ties to
    this value."""

    EXPENSE = "expense", "Expense"
