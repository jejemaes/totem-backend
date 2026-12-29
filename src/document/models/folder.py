from django.db import models
from django.utils import timezone

from core.orm.fields import ULIDField
from core.orm.parent_path import ParentPathModelMixin, parent_path_constraints

FOLDER_MAX_DEPTH = 5


class DocumentFolderQuerySet(models.QuerySet):

    def update(self, **kwargs):
        # `auto_now` only runs on `Model.save()` and on inserts, while the
        # services update through `queryset.update()`: as `DocumentQuerySet.update`.
        kwargs.setdefault("update_date", timezone.now())
        return super().update(**kwargs)


class DocumentFolder(ParentPathModelMixin, models.Model):
    """A folder of documents, in a tree of folders. A document is in one folder
    at most (`Document.folder`), or in none.

    The tree -- `parent_path`, its depth, its cycles -- is kept by
    `DocumentFolderService` (see `ParentPathMixin`): the admin edits no parent
    and adds no folder. A folder holding a document or a folder cannot be
    deleted: emptied first.
    """

    PARENT_PATH_MAX_DEPTH = FOLDER_MAX_DEPTH

    id = ULIDField("ID", primary_key=True)
    name = models.CharField("Name", max_length=256)
    parent = models.ForeignKey(
        "document.DocumentFolder",
        verbose_name="Parent",
        related_name="children",
        null=True,
        blank=True,
        # Not CASCADE: the documents below would be deleted by the collector,
        # which does not go through `Model.delete()`, and their files would stay
        # in the storage (see `Document.folder`).
        on_delete=models.PROTECT,
        help_text="The folder this one is in; none for a folder at the top.",
    )
    create_date = models.DateTimeField("Create Date", auto_now_add=True)
    update_date = models.DateTimeField("Update Date", auto_now=True)

    objects = DocumentFolderQuerySet.as_manager()

    class Meta:
        verbose_name = "Document Folder"
        verbose_name_plural = "Document Folders"
        # No unique name among siblings, yet: on the roots, it would need
        # `nulls_distinct=False`.
        constraints = parent_path_constraints(FOLDER_MAX_DEPTH)

    def __str__(self):
        return self.name
