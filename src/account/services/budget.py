from core.services import CreateMixin, DeleteMixin, ReadMixin, ServiceBase, UpdateMixin
from account.models import Budget
from account.schemas import BudgetCreateSchema, BudgetUpdateSchema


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
