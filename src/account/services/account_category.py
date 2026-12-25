from core.services import CreateMixin, DeleteMixin, ReadMixin, ServiceBase, UpdateMixin
from account.models import AccountCategory
from account.schemas import AccountCategoryCreateSchema, AccountCategoryUpdateSchema


class AccountCategoryService(
    CreateMixin[AccountCategoryCreateSchema],
    ReadMixin,
    UpdateMixin[AccountCategoryUpdateSchema],
    DeleteMixin,
    ServiceBase[AccountCategory],
):
    pass
