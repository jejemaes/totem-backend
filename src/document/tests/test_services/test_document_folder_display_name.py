from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from core.testing import ServiceTestCaseMixin
from document.services import DocumentFolderService

from document.tests.test_services.common_document_folder import (
    FOLDER_COUNCIL_ID,
    FOLDER_INBOX_ID,
    FOLDER_UNKNOWN_ID,
    DocumentFolderServiceCommonMixin,
)


class DocumentFolderDisplayNameServiceTest(DocumentFolderServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ No access rules tests: no `BaseRule` is registered for `DocumentFolder`. """

    def setUp(self):
        super().setUp()
        self.service = self.get_service(DocumentFolderService, user=self.user_frodon)

    # ------------------------------------------
    # Display Name
    # ------------------------------------------

    @parameterized.expand(
        [
            # The roles of the acting user, then the records.
            ("one pk", [FOLDER_COUNCIL_ID], 2, [FOLDER_COUNCIL_ID]),
            ("in the order of the pks", [FOLDER_INBOX_ID, FOLDER_COUNCIL_ID], 2, [FOLDER_INBOX_ID, FOLDER_COUNCIL_ID]),
            ("a repeated pk appears once", [FOLDER_COUNCIL_ID, FOLDER_COUNCIL_ID], 2, [FOLDER_COUNCIL_ID]),
            ("an unknown pk is absent", [FOLDER_UNKNOWN_ID, FOLDER_COUNCIL_ID], 2, [FOLDER_COUNCIL_ID]),
            # A ULID field coerces any string: it reaches the database.
            ("a malformed pk is absent", ["not-a-ulid"], 2, []),
            ("no pk", [], 0, []),
        ]
    )
    def test_display_name(self, label, pks, query_count, expected_pks):
        with self.assertNumQueries(query_count):
            records = async_to_sync(self.service.display_name)(pks, ["id", "name"])

        self.assertEqual([record.pk for record in records], expected_pks)
        for record in records:
            self.assertFalse({"name"} & record.get_deferred_fields())
            self.assertIn("parent_path", record.get_deferred_fields())
