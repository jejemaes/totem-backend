from django.db import models
from django.db.models import Q

from core.orm.fields import ULIDField
from core.orm.parent_path import ParentPathModelMixin, parent_path_constraints

# What `parent_path` held before it became generic, 256 characters of ULIDs:
# kept, so that no menu in place is refused by the depth constraint.
MENU_MAX_DEPTH = 9


class Menu(ParentPathModelMixin, models.Model):
    """An item of a menu, in a tree of menu items.

    `parent_path` is written by `MenuService` only (see `ParentPathMixin`): the
    admin edits no parent and adds no item.
    """

    PARENT_PATH_MAX_DEPTH = MENU_MAX_DEPTH

    id = ULIDField("ID", primary_key=True)
    name = models.CharField(
        "Title", max_length=256, null=False, blank=False)
    parent = models.ForeignKey('website.Menu', null=True, blank=True, related_name="children", on_delete=models.PROTECT)
    create_date = models.DateTimeField("Create Date", auto_now_add=True)
    sequence = models.IntegerField("Sequence", default=20, null=False, help_text="Ordering menu items")
    # target
    page = models.ForeignKey('website.Page', verbose_name="Target Page", null=True,
                             blank=True, on_delete=models.PROTECT)
    link = models.CharField(
        "Target Link", max_length=256, null=True, blank=True)
    new_window = models.BooleanField(
        "Open in a new window", default=False, null=False, blank=True)

    @property
    def url(self):
        if self.page_id:
            return f"/page/{self.page.slug}/"
        return self.link or '#'

    class Meta:
        verbose_name = "Menu Item"
        verbose_name_plural = "Menu Items"
        constraints = [
            models.CheckConstraint(
                condition=(Q(parent__isnull=False) & (Q(link__isnull=False) | Q(page__isnull=False))) | (Q(parent__isnull=True)),
                name='%(class)s_page_or_link',
                violation_error_message="Menu must be linked to an URL or a page."
            ),
            *parent_path_constraints(MENU_MAX_DEPTH),
        ]

    def __str__(self) -> str:  # pylint: disable=E0307
        return self.name
