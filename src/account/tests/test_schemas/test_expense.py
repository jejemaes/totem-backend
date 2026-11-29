from django.test import SimpleTestCase

from account.schemas import ExpenseDisplayNameSchema
from payment.schemas import PaymentExpenseTargetSchema


class ExpenseSchemaTest(SimpleTestCase):

    def test_payment_target_reads_the_display_name(self):
        # `payment` declares its own copy, as it cannot import ours: see
        # `PaymentExpenseTargetSchema`. A field added here must be added there.
        self.assertEqual(
            list(PaymentExpenseTargetSchema.model_fields), list(ExpenseDisplayNameSchema.model_fields)
        )
