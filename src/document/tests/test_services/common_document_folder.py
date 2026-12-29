from core.testing import with_parent_paths
from document.models import DocumentFolder

from document.tests.test_services.common_document_tag import DocumentTagServiceCommonMixin

FOLDER_ARCHIVES_ID = "01JF0000000000000000000001"
FOLDER_COUNCIL_ID = "01JF0000000000000000000002"
FOLDER_RINGS_ID = "01JF0000000000000000000003"
FOLDER_LETTERS_ID = "01JF0000000000000000000004"
FOLDER_INBOX_ID = "01JF0000000000000000000005"

FOLDER_UNKNOWN_ID = "01JF0000000000000000000099"


class DocumentFolderServiceCommonMixin(DocumentTagServiceCommonMixin):
    """ Two trees of folders, on top of the tags:

        Archives of Rivendell (FOLDER_ARCHIVES_ID)
         |- Council           (FOLDER_COUNCIL_ID)
         |   |- Rings         (FOLDER_RINGS_ID)
         |- Letters           (FOLDER_LETTERS_ID)
        Inbox                 (FOLDER_INBOX_ID)

    Data only.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # One call: `with_parent_paths` derives each path from the parent
        # instance, so parents only have to come before their children.
        cls.folder_archives = DocumentFolder(id=FOLDER_ARCHIVES_ID, name="Archives of Rivendell")
        cls.folder_council = DocumentFolder(id=FOLDER_COUNCIL_ID, name="Council", parent=cls.folder_archives)
        cls.folder_rings = DocumentFolder(id=FOLDER_RINGS_ID, name="Rings", parent=cls.folder_council)
        cls.folder_letters = DocumentFolder(id=FOLDER_LETTERS_ID, name="Letters", parent=cls.folder_archives)
        cls.folder_inbox = DocumentFolder(id=FOLDER_INBOX_ID, name="Inbox")
        DocumentFolder.objects.bulk_create(with_parent_paths(
            cls.folder_archives, cls.folder_council, cls.folder_rings, cls.folder_letters, cls.folder_inbox,
        ))
