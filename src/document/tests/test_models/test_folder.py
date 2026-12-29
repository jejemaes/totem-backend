from django.contrib.admin.sites import site
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import RequestFactory, TestCase

from core.testing import create_with_parent_path
from document.models import Document, DocumentFolder
from document.models.folder import FOLDER_MAX_DEPTH
from document.tests.common import DocumentTestMixin


class TestDocumentFolderModel(DocumentTestMixin, TestCase):
    """ What holds around the service: the `PROTECT` foreign keys and the
    constraints. The path itself is `DocumentFolderService`'s, and so are its
    tests. """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.archives = create_with_parent_path(DocumentFolder, name="Archives of Rivendell")
        cls.council = create_with_parent_path(DocumentFolder, name="Council", parent=cls.archives)

    def test_a_folder_holding_a_document_cannot_be_deleted(self):
        # Not CASCADE: the collector would delete the document without
        # `Model.delete()`, and leave its file in the storage.
        Document.objects.filter(pk=self.document_notes.pk).update(folder=self.council)

        with self.assertRaises(ProtectedError):
            DocumentFolder.objects.filter(pk=self.council.pk).delete()

    def test_a_folder_holding_a_folder_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            DocumentFolder.objects.filter(pk=self.archives.pk).delete()

    def test_an_empty_folder_is_deleted(self):
        DocumentFolder.objects.filter(pk=self.council.pk).delete()

        self.assertFalse(DocumentFolder.objects.filter(pk=self.council.pk).exists())

    def test_a_folder_cannot_be_its_own_parent(self):
        with self.assertRaisesMessage(IntegrityError, "document_documentfolder_parent_not_self"):
            with transaction.atomic():
                DocumentFolder.objects.filter(pk=self.archives.pk).update(parent=self.archives.pk)

    def test_the_depth_is_bounded_by_a_constraint(self):
        full = "".join(f"{self.archives.pk}/" for _ in range(FOLDER_MAX_DEPTH))
        DocumentFolder.objects.filter(pk=self.archives.pk).update(parent_path=full)

        with self.assertRaisesMessage(IntegrityError, "document_documentfolder_parent_path_depth"):
            with transaction.atomic():
                DocumentFolder.objects.filter(pk=self.archives.pk).update(parent_path=f"{full}{self.archives.pk}/")

    def test_update_stamps_the_update_date(self):
        # `auto_now` does not run on `queryset.update()`, which the services use.
        before = DocumentFolder.objects.get(pk=self.council.pk).update_date

        DocumentFolder.objects.filter(pk=self.council.pk).update(name="Council of Elrond")

        self.assertGreater(DocumentFolder.objects.get(pk=self.council.pk).update_date, before)

    def test_no_check_error(self):
        self.assertEqual([error.id for error in DocumentFolder.check()], [])


class TestDocumentFolderAdmin(TestCase):
    """ The admin writes through `Model.save()`, which writes no path: it edits
    no parent, and adds nothing. """

    def setUp(self):
        self.model_admin = site._registry[DocumentFolder]
        self.request = RequestFactory().get("/")

    def test_no_addition(self):
        self.assertFalse(self.model_admin.has_add_permission(self.request))

    def test_the_parent_is_read_only(self):
        self.assertLessEqual({"parent", "parent_path"}, set(self.model_admin.get_readonly_fields(self.request)))
