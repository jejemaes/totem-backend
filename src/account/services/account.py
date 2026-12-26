from core.services import CreateMixin, DeleteMixin, ReadMixin, ServiceBase, UpdateMixin
from account.models import Account
from account.schemas import AccountCreateSchema, AccountUpdateSchema


class AccountService(
    CreateMixin[AccountCreateSchema],
    ReadMixin,
    UpdateMixin[AccountUpdateSchema],
    DeleteMixin,
    ServiceBase[Account],
):
    """Deleting an account with movements is refused by its `PROTECT` foreign key,
    reported as a validation error by `DeleteMixin`: deactivate it instead."""
