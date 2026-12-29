from asgiref.sync import async_to_sync
from django.test import TestCase
from parameterized import parameterized

from core.testing import ServiceTestCaseMixin, with_parent_paths
from document.models import DocumentFolder
from document.services import DocumentFolderService

from document.tests.test_services.common_document_folder import (
    FOLDER_ARCHIVES_ID,
    FOLDER_COUNCIL_ID,
    FOLDER_INBOX_ID,
    FOLDER_LETTERS_ID,
    FOLDER_RINGS_ID,
    FOLDER_UNKNOWN_ID,
    DocumentFolderServiceCommonMixin,
)


class DocumentFolderReadTreeServiceTest(DocumentFolderServiceCommonMixin, ServiceTestCaseMixin, TestCase):
    """ `read_tree` and `read_forest`, from `ParentPathMixin`: on the service
    only, no route exposes them.

    No access rules tests: no `BaseRule` is registered for `DocumentFolder`.
    """

    def setUp(self):
        super().setUp()
        self.service = self.get_service(DocumentFolderService, user=self.user_frodon)

    # ------------------------------------------
    # Read Tree
    # ------------------------------------------

    @parameterized.expand(
        [
            # The children by name, at any depth.
            ("a whole tree", FOLDER_ARCHIVES_ID, [(FOLDER_COUNCIL_ID, [FOLDER_RINGS_ID]), (FOLDER_LETTERS_ID, [])]),
            # A path starts at the top of its tree: rooted on an inner folder,
            # the root's own path is read first, then its subtree.
            ("the subtree of an inner folder", FOLDER_COUNCIL_ID, [(FOLDER_RINGS_ID, [])]),
            ("a folder at the top, empty", FOLDER_INBOX_ID, []),
        ]
    )
    def test_read_tree(self, label, root_pk, expected_children):
        # The roles, the root's path, then the subtree.
        with self.assertNumQueries(3):
            node = async_to_sync(self.service.read_tree)(root_pk)

        self.assertEqual(node.data.pk, root_pk)
        # A root of its own tree, even when the folder has a parent: the parent
        # sits outside the subtree asked for.
        self.assertIsNone(node.parent)
        self.assertEqual(
            [(child.data.pk, [grandchild.data.pk for grandchild in child.children]) for child in node.children],
            expected_children,
        )

    @parameterized.expand(
        [
            # Degrades rather than raises.
            ("no pk", None, 0),
            ("an unknown pk", FOLDER_UNKNOWN_ID, 2),
            ("a malformed pk", "not-a-ulid", 2),
        ]
    )
    def test_read_tree_not_found(self, label, root_pk, query_count):
        with self.assertNumQueries(query_count):
            self.assertIsNone(async_to_sync(self.service.read_tree)(root_pk))

    # ------------------------------------------
    # Read Forest
    # ------------------------------------------

    def test_read_forest(self):
        # Read before its own parent, the Inbox, and before the Archives: the
        # tree puts an empty node for the Inbox in first, which must not put the
        # Inbox before the Archives.
        annals, = with_parent_paths(DocumentFolder(name="Annals", parent=self.folder_inbox))
        annals.save()

        # The roles, then every folder: no root to resolve first.
        with self.assertNumQueries(2):
            roots = async_to_sync(self.service.read_forest)()

        self.assertEqual(
            [(root.data.pk, [child.data.pk for child in root.children]) for root in roots],
            [(FOLDER_ARCHIVES_ID, [FOLDER_COUNCIL_ID, FOLDER_LETTERS_ID]), (FOLDER_INBOX_ID, [annals.pk])],
        )
        self.assertEqual([child.data.pk for child in roots[0].children[0].children], [FOLDER_RINGS_ID])
