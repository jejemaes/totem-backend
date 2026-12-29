from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from document.models import Document
from document.schemas import DocumentFilterSchema
from document.services import DocumentService

from document.tests.test_services.common_document import (
    DOCUMENT_MINUTES_ID,
    DOCUMENT_NOTES_ID,
    DOCUMENT_UNKNOWN_ID,
    DocumentServiceCommonMixin,
)
from document.tests.test_services.common_document_folder import (
    FOLDER_ARCHIVES_ID,
    FOLDER_COUNCIL_ID,
    FOLDER_INBOX_ID,
    FOLDER_RINGS_ID,
    FOLDER_UNKNOWN_ID,
)

# As the common data leaves them.
FOLDERS = {DOCUMENT_NOTES_ID: FOLDER_COUNCIL_ID, DOCUMENT_MINUTES_ID: None}


class DocumentMoveServiceTest(DocumentServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `move`: the documents a filter selects, filed in a folder or in none,
    through `update`. The notes are in Council, the minutes in no folder.

    No access rules tests: no `BaseRule` is registered for `Document`.
    """

    def setUp(self):
        super().setUp()
        self.service = self.get_service(DocumentService, user=self.user_frodon)

    # ------------------------------------------
    # Move
    # ------------------------------------------

    @parameterized.expand(
        [
            # The roles, the folder resolved, then the update: the rows read, the
            # UPDATE, and the refetch `update` hands its postprocess.
            ("both, into a folder", DocumentFilterSchema(id=f"{DOCUMENT_NOTES_ID},{DOCUMENT_MINUTES_ID}"), FOLDER_INBOX_ID, 6, 2,
             {DOCUMENT_NOTES_ID: FOLDER_INBOX_ID, DOCUMENT_MINUTES_ID: FOLDER_INBOX_ID}),
            # No folder to resolve.
            ("out of any folder", DocumentFilterSchema(id=DOCUMENT_NOTES_ID), None, 5, 1, {DOCUMENT_NOTES_ID: None}),
            # Any filter of the list: the content of a folder, at any depth.
            ("a tree emptied into another folder", DocumentFilterSchema(folder_tree=FOLDER_ARCHIVES_ID), FOLDER_RINGS_ID, 6, 1,
             {DOCUMENT_NOTES_ID: FOLDER_RINGS_ID}),
            ("the documents in no folder", DocumentFilterSchema(folder="null"), FOLDER_COUNCIL_ID, 6, 1,
             {DOCUMENT_MINUTES_ID: FOLDER_COUNCIL_ID}),
            # Nothing selected is no error: nothing moves.
            ("matching nothing", DocumentFilterSchema(id=DOCUMENT_UNKNOWN_ID), FOLDER_INBOX_ID, 5, 0, {}),
        ]
    )
    def test_move(self, label, filters, folder, query_count, expected_count, moved):
        with self.assertNumQueries(query_count):
            count = async_to_sync(self.service.move)(filters, folder)

        self.assertEqual(count, expected_count)
        self.assertEqual(dict(Document.objects.values_list("pk", "folder_id")), {**FOLDERS, **moved})

    @parameterized.expand(
        [
            # Refused before any query: it would be every document.
            ("no filter", DocumentFilterSchema(), FOLDER_INBOX_ID, 0, {"filters": ["filters"]}),
            ("an empty filter", {}, FOLDER_INBOX_ID, 0, {"filters": ["filters"]}),
            # Resolved through its service, as for an update: keyed by the index
            # of the payload.
            ("an unknown folder", DocumentFilterSchema(id=DOCUMENT_NOTES_ID), FOLDER_UNKNOWN_ID, 2, {0: ["folder"]}),
        ]
    )
    def test_move_invalid(self, label, filters, folder, query_count, errors):
        with self.assertNumQueries(query_count):
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(self.service.move)(filters, folder)

        self.assertEqual({key: list(value) for key, value in ctx.exception.dict().items()}, errors)
        self.assertEqual(dict(Document.objects.values_list("pk", "folder_id")), FOLDERS)
