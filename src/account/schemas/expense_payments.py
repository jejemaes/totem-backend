"""The payments of an expense, as its routes read and write them
(`ExpenseController`, through `PaymentTargetModelControllerMixin`).

The schemas of `payment`, under names of their own. No target in the response:
the expense is the one of the path."""

from payment.schemas import PaymentChangeSchema, PaymentOfDocumentSchema, PaymentRegisterSchema


class ExpensePaymentSchema(PaymentOfDocumentSchema):
    pass


class ExpensePaymentCreateSchema(PaymentRegisterSchema):
    pass


class ExpensePaymentUpdateSchema(PaymentChangeSchema):
    pass
