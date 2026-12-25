from core.services import (
    CreateMixin,
    DeleteMixin,
    ReadMixin,
    ResequenceMixin,
    ServiceBase,
    UpdateMixin,
)
from account.models import BudgetLine
from account.schemas import BudgetLineCreateSchema, BudgetLineUpdateSchema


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
