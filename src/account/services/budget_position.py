from core.services import (
    CreateMixin,
    DeleteMixin,
    Dimension,
    GroupByMixin,
    ReadMixin,
    ResequenceMixin,
    ServiceBase,
    UpdateMixin,
    number_measures,
)
from account.models import BudgetPosition
from account.schemas import BudgetPositionCreateSchema, BudgetPositionUpdateSchema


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
