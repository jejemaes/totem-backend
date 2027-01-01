from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from document.models import Document, DocumentFolder
from document.schemas import DocumentFolderCreateSchema, DocumentFolderFilterSchema, DocumentFolderUpdateSchema
from document.services import DocumentFolderService

from document.tests.test_services.common_document import DOCUMENT_MINUTES_ID, DOCUMENT_NOTES_ID, DocumentServiceCommonMixin
from document.tests.test_services.common_document_folder import (
    FOLDER_ARCHIVES_ID,
    FOLDER_COUNCIL_ID,
    FOLDER_INBOX_ID,
    FOLDER_LETTERS_ID,
    FOLDER_RINGS_ID,
    FOLDER_UNKNOWN_ID,
)

ALL_FOLDER_IDS = [FOLDER_ARCHIVES_ID, FOLDER_COUNCIL_ID, FOLDER_RINGS_ID, FOLDER_LETTERS_ID, FOLDER_INBOX_ID]

# As the common data leaves them.
PATHS = {
    FOLDER_ARCHIVES_ID: f"{FOLDER_ARCHIVES_ID}/",
    FOLDER_COUNCIL_ID: f"{FOLDER_ARCHIVES_ID}/{FOLDER_COUNCIL_ID}/",
    FOLDER_RINGS_ID: f"{FOLDER_ARCHIVES_ID}/{FOLDER_COUNCIL_ID}/{FOLDER_RINGS_ID}/",
    FOLDER_LETTERS_ID: f"{FOLDER_ARCHIVES_ID}/{FOLDER_LETTERS_ID}/",
    FOLDER_INBOX_ID: f"{FOLDER_INBOX_ID}/",
}


class DocumentFolderServiceTest(DocumentServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `DocumentFolderService`: create, read, update, delete. `parent_path` is
    kept by `ParentPathMixin` on every write: each test reads the paths back.
    The notes of the Council are in Council; the minutes in no folder.

    No access rules tests: no `BaseRule` is registered for `DocumentFolder`.
    """

    def setUp(self):
        super().setUp()
        self.service = self.get_service(DocumentFolderService, user=self.user_frodon)

    # ------------------------------------------
    # Create
    # ------------------------------------------

    @parameterized.expand(
        [
            ("a folder at the top", {"name": "Drafts"}, 5, []),
            # The parent is resolved through its service, one query more.
            ("a child", {"name": "Treaties", "parent": FOLDER_ARCHIVES_ID}, 6, [FOLDER_ARCHIVES_ID]),
            ("at the deepest", {"name": "The One", "parent": FOLDER_RINGS_ID}, 6, [FOLDER_ARCHIVES_ID, FOLDER_COUNCIL_ID, FOLDER_RINGS_ID]),
        ]
    )
    def test_create(self, label, payload, query_count, ancestors):
        with self.assertNumQueries(query_count):
            instances = async_to_sync(self.service.create)([DocumentFolderCreateSchema(**payload)])

        self.assertEqual([folder.name for folder in instances], [payload["name"]])
        folder = DocumentFolder.objects.get(pk=instances[0].pk)
        self.assertEqual(folder.parent_id, payload.get("parent"))
        self.assertEqual(folder.parent_path, "".join(f"{pk}/" for pk in [*ancestors, folder.pk]))

    def test_create_invalid(self):
        # Rings is 3 levels deep: with a depth of 3, nothing goes below it.
        # Refused by `validate_data`, inside the transaction, before the INSERT.
        with patch.object(DocumentFolder, "PARENT_PATH_MAX_DEPTH", 3):
            with self.assertNumQueries(5):
                with self.assertRaises(ServiceValidationMultiError) as ctx:
                    async_to_sync(self.service.create)([DocumentFolderCreateSchema(name="The One", parent=FOLDER_RINGS_ID)])

        self.assertEqual(list(ctx.exception.dict()[0]), ["parent"])
        self.assertIn("at most 3 levels deep", str(ctx.exception.dict()))
        self.assertEqual(DocumentFolder.objects.count(), 5)

    def test_create_refuses_a_dict(self):
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                async_to_sync(self.service.create)([{"name": "Drafts"}])

        self.assertEqual(DocumentFolder.objects.count(), 5)

    def test_create_relations(self):
        # The roles, then the parent asked, before the transaction.
        with self.assertNumQueries(2):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.create)([DocumentFolderCreateSchema(name="Drafts", parent=FOLDER_UNKNOWN_ID)])

        self.assertEqual(list(ctx.exception.dict()[0]), ["parent"])
        self.assertEqual(DocumentFolder.objects.count(), 5)

    def test_create_batch(self):
        with self.assertNumQueries(6):
            instances = async_to_sync(self.service.create)([
                DocumentFolderCreateSchema(name="Drafts"),
                DocumentFolderCreateSchema(name="Treaties", parent=FOLDER_ARCHIVES_ID),
            ])

        self.assertEqual([folder.name for folder in instances], ["Drafts", "Treaties"])
        self.assertEqual(
            [DocumentFolder.objects.get(pk=folder.pk).parent_path for folder in instances],
            [f"{instances[0].pk}/", f"{FOLDER_ARCHIVES_ID}/{instances[1].pk}/"],
        )

    def test_default_values(self):
        with self.assertNumQueries(0):
            values = async_to_sync(self.service.default_values)(None)

        self.assertEqual({name: value for name, value in values.items() if value is not None}, {})

    # ------------------------------------------
    # Read
    # ------------------------------------------

    @parameterized.expand(
        [
            ("no filter", None, ALL_FOLDER_IDS),
            ("the direct children", DocumentFolderFilterSchema(parent=FOLDER_ARCHIVES_ID), [FOLDER_COUNCIL_ID, FOLDER_LETTERS_ID]),
            ("the folders at the top", DocumentFolderFilterSchema(parent="null"), [FOLDER_ARCHIVES_ID, FOLDER_INBOX_ID]),
            # At any depth, the root included.
            ("a whole tree", DocumentFolderFilterSchema(root=FOLDER_ARCHIVES_ID), [FOLDER_ARCHIVES_ID, FOLDER_COUNCIL_ID, FOLDER_RINGS_ID, FOLDER_LETTERS_ID]),
            ("the subtree of an inner folder", DocumentFolderFilterSchema(root=FOLDER_COUNCIL_ID), [FOLDER_COUNCIL_ID, FOLDER_RINGS_ID]),
            ("an unknown folder", DocumentFolderFilterSchema(root=FOLDER_UNKNOWN_ID), []),
            ("a search term", DocumentFolderFilterSchema(search="COUN"), [FOLDER_COUNCIL_ID]),
        ]
    )
    def test_read_filters(self, label, filters, expected_pks):
        with self.assertNumQueries(2):
            pks = [folder.pk for folder in async_to_sync(self.service.read)(filters)]

        self.assertCountEqual(pks, expected_pks)

    @parameterized.expand(
        [
            ("by name", ["name"], [FOLDER_ARCHIVES_ID, FOLDER_COUNCIL_ID, FOLDER_INBOX_ID, FOLDER_LETTERS_ID, FOLDER_RINGS_ID]),
            # The materialized path orders a tree depth first.
            ("by path", ["parent_path"], ALL_FOLDER_IDS),
        ]
    )
    def test_read_ordering(self, label, ordering, expected_pks):
        with self.assertNumQueries(2):
            pks = [folder.pk for folder in async_to_sync(self.service.read)(ordering=ordering)]

        self.assertEqual(pks, expected_pks)

    def test_read_fields(self):
        # The parent is prefetched, with the fields asked on it.
        with self.assertNumQueries(3):
            folders = list(async_to_sync(self.service.read)({"id": FOLDER_RINGS_ID}, fields=["id", "parent__name"]))
            parent_name = folders[0].parent.name

        self.assertEqual(parent_name, "Council")
        self.assertIn("parent_path", folders[0].get_deferred_fields())

    # ------------------------------------------
    # Update
    # ------------------------------------------

    @parameterized.expand(
        [
            # A name leaves the paths alone.
            ("the name", FOLDER_COUNCIL_ID, {"name": "Council of Elrond"}, 5, {}),
            # The moved folder and everything below it.
            (
                "a subtree moved across",
                FOLDER_COUNCIL_ID,
                {"parent": FOLDER_INBOX_ID},
                7,
                {
                    FOLDER_COUNCIL_ID: f"{FOLDER_INBOX_ID}/{FOLDER_COUNCIL_ID}/",
                    FOLDER_RINGS_ID: f"{FOLDER_INBOX_ID}/{FOLDER_COUNCIL_ID}/{FOLDER_RINGS_ID}/",
                },
            ),
            (
                "a subtree moved to the top",
                FOLDER_COUNCIL_ID,
                {"parent": None},
                6,
                {
                    FOLDER_COUNCIL_ID: f"{FOLDER_COUNCIL_ID}/",
                    FOLDER_RINGS_ID: f"{FOLDER_COUNCIL_ID}/{FOLDER_RINGS_ID}/",
                },
            ),
            # Down: one query more, the height of the subtree moved.
            (
                "a folder moved down",
                FOLDER_INBOX_ID,
                {"parent": FOLDER_RINGS_ID},
                8,
                {FOLDER_INBOX_ID: f"{FOLDER_ARCHIVES_ID}/{FOLDER_COUNCIL_ID}/{FOLDER_RINGS_ID}/{FOLDER_INBOX_ID}/"},
            ),
        ]
    )
    def test_update(self, label, pk, payload, query_count, moved_paths):
        with self.assertNumQueries(query_count):
            count, queryset = async_to_sync(self.service.update)({"id": pk}, DocumentFolderUpdateSchema(**payload))

        self.assertEqual(count, 1)
        self.assertEqual([folder.pk for folder in queryset], [pk])
        self.assertEqual(dict(DocumentFolder.objects.values_list("pk", "parent_path")), {**PATHS, **moved_paths})
        # The documents stay in their folder, wherever it goes.
        self.assertEqual(Document.objects.get(pk=DOCUMENT_NOTES_ID).folder_id, FOLDER_COUNCIL_ID)
        if "name" in payload:
            self.assertEqual(DocumentFolder.objects.get(pk=pk).name, payload["name"])

    def test_update_partial(self):
        async_to_sync(self.service.update)({"id": FOLDER_RINGS_ID}, DocumentFolderUpdateSchema(name="Rings of Power"))

        folder = DocumentFolder.objects.get(pk=FOLDER_RINGS_ID)
        self.assertEqual((folder.name, folder.parent_id, folder.parent_path), ("Rings of Power", FOLDER_COUNCIL_ID, PATHS[FOLDER_RINGS_ID]))

    @parameterized.expand(
        [
            # `validate_data` during an update: keyed by the pk of the record.
            ("its own parent", FOLDER_COUNCIL_ID, DocumentFolderUpdateSchema(parent=FOLDER_COUNCIL_ID), 6, {FOLDER_COUNCIL_ID: ["parent"]}),
            ("under its own child", FOLDER_ARCHIVES_ID, DocumentFolderUpdateSchema(parent=FOLDER_COUNCIL_ID), 6, {FOLDER_ARCHIVES_ID: ["parent"]}),
            ("under its own grandchild", FOLDER_ARCHIVES_ID, DocumentFolderUpdateSchema(parent=FOLDER_RINGS_ID), 6, {FOLDER_ARCHIVES_ID: ["parent"]}),
            # Resolved before any row is read: keyed by the index of the payload.
            ("unknown parent", FOLDER_COUNCIL_ID, DocumentFolderUpdateSchema(parent=FOLDER_UNKNOWN_ID), 2, {0: ["parent"]}),
            # Built unvalidated, as another caller than the API could.
            ("name set to null", FOLDER_COUNCIL_ID, DocumentFolderUpdateSchema.model_construct(name=None), 0, {0: ["name"]}),
        ]
    )
    def test_update_invalid(self, label, pk, data, query_count, errors):
        with self.assertNumQueries(query_count):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.update)({"id": pk}, data)

        self.assertEqual({key: list(value) for key, value in ctx.exception.dict().items()}, errors)
        self.assertEqual(dict(DocumentFolder.objects.values_list("pk", "parent_path")), PATHS)

    @parameterized.expand(
        [
            # Council is 2 levels high: under Letters (2), Rings would reach 4.
            ("a subtree moved one level down", FOLDER_COUNCIL_ID, FOLDER_LETTERS_ID),
            ("a folder under the deepest", FOLDER_INBOX_ID, FOLDER_RINGS_ID),
        ]
    )
    def test_update_too_deep(self, label, pk, parent_pk):
        with patch.object(DocumentFolder, "PARENT_PATH_MAX_DEPTH", 3):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.update)({"id": pk}, DocumentFolderUpdateSchema(parent=parent_pk))

        self.assertEqual(list(ctx.exception.dict()[pk]), ["parent"])
        self.assertIn("at most 3 levels deep", str(ctx.exception.dict()))
        self.assertEqual(dict(DocumentFolder.objects.values_list("pk", "parent_path")), PATHS)

    def test_update_refuses_a_dict(self):
        with self.assertNumQueries(0):
            with self.assertRaises(TypeError):
                async_to_sync(self.service.update)({"id": FOLDER_INBOX_ID}, {"name": "Outbox"})

        self.assertEqual(DocumentFolder.objects.get(pk=FOLDER_INBOX_ID).name, "Inbox")

    def test_update_batch(self):
        # The two children of the Archives, moved together under the Inbox.
        with self.assertNumQueries(7):
            count, queryset = async_to_sync(self.service.update)(
                DocumentFolderFilterSchema(parent=FOLDER_ARCHIVES_ID), DocumentFolderUpdateSchema(parent=FOLDER_INBOX_ID)
            )

        self.assertEqual(count, 2)
        self.assertCountEqual([folder.pk for folder in queryset], [FOLDER_COUNCIL_ID, FOLDER_LETTERS_ID])
        self.assertEqual(
            dict(DocumentFolder.objects.values_list("pk", "parent_path")),
            {
                **PATHS,
                FOLDER_COUNCIL_ID: f"{FOLDER_INBOX_ID}/{FOLDER_COUNCIL_ID}/",
                FOLDER_RINGS_ID: f"{FOLDER_INBOX_ID}/{FOLDER_COUNCIL_ID}/{FOLDER_RINGS_ID}/",
                FOLDER_LETTERS_ID: f"{FOLDER_INBOX_ID}/{FOLDER_LETTERS_ID}/",
            },
        )

    def test_update_not_found(self):
        with self.assertNumQueries(4):
            count, queryset = async_to_sync(self.service.update)({"id": FOLDER_UNKNOWN_ID}, DocumentFolderUpdateSchema(name="Outbox"))

        self.assertEqual((count, list(queryset)), (0, []))
        self.assertFalse(DocumentFolder.objects.filter(name="Outbox").exists())

    # ------------------------------------------
    # Delete
    # ------------------------------------------

    @parameterized.expand(
        [
            # One query first: whether a project generated one of them
            # (`_delete_preprocess`).
            ("an empty folder", {"id": FOLDER_INBOX_ID}, 8, 1),
            ("an empty leaf", {"id": FOLDER_LETTERS_ID}, 8, 1),
            ("nothing matches", {"id": FOLDER_UNKNOWN_ID}, 5, 0),
        ]
    )
    def test_delete(self, label, filters, query_count, affected):
        with self.assertNumQueries(query_count):
            count = async_to_sync(self.service.delete)(filters)

        self.assertEqual(count, affected)
        self.assertEqual(DocumentFolder.objects.count(), 5 - affected)
        self.assertFalse(DocumentFolder.objects.filter(**filters).exists())
        self.assertEqual(Document.objects.count(), 2)

    @parameterized.expand(
        [
            # `Document.folder` is PROTECT: a folder holding a document stays,
            # and so does the document, with its file.
            ("a folder holding a document", {"id": FOLDER_COUNCIL_ID}, "Document.folder"),
            # `DocumentFolder.parent` is PROTECT: emptied first.
            ("a folder holding a folder", {"id": FOLDER_ARCHIVES_ID}, "DocumentFolder.parent"),
        ]
    )
    def test_delete_protected(self, label, filters, relation):
        # Refused by the collector, before any DELETE, once it has looked up
        # both protecting relations: the documents and the folders. After the
        # check that no project generated it.
        with self.assertNumQueries(8):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.delete)(filters)

        self.assertEqual(ctx.exception.code, "protected_error")
        self.assertIn(relation, str(ctx.exception.dict()["__all__"]))
        self.assertEqual(DocumentFolder.objects.count(), 5)
        self.assertEqual(Document.objects.get(pk=DOCUMENT_NOTES_ID).folder_id, FOLDER_COUNCIL_ID)

    def test_delete_once_emptied(self):
        # The way to delete a folder: move its documents out, then delete it.
        Document.objects.filter(pk=DOCUMENT_NOTES_ID).update(folder=None)

        self.assertEqual(async_to_sync(self.service.delete)({"id": FOLDER_RINGS_ID}), 1)
        self.assertEqual(async_to_sync(self.service.delete)({"id": FOLDER_COUNCIL_ID}), 1)
        self.assertCountEqual(
            DocumentFolder.objects.values_list("pk", flat=True), [FOLDER_ARCHIVES_ID, FOLDER_LETTERS_ID, FOLDER_INBOX_ID]
        )
        self.assertIsNone(Document.objects.get(pk=DOCUMENT_NOTES_ID).folder_id)
        self.assertTrue(Document.objects.filter(pk=DOCUMENT_MINUTES_ID).exists())
