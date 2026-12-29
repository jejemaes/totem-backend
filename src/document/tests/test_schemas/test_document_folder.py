from django.test import SimpleTestCase
from parameterized import parameterized
from pydantic import ValidationError as PydanticValidationError

from document.schemas import DocumentFolderCreateSchema, DocumentFolderFilterSchema, DocumentFolderUpdateSchema


class DocumentFolderSchemaTest(SimpleTestCase):

    @parameterized.expand(
        [
            ("name missing", {"parent": "01JF0000000000000000000001"}, "name"),
            ("name set to null", {"name": None}, "name"),
        ]
    )
    def test_create_schema_invalid(self, label, payload, field):
        with self.assertRaises(PydanticValidationError) as ctx:
            DocumentFolderCreateSchema(**payload)

        self.assertEqual([error["loc"][0] for error in ctx.exception.errors()], [field])

    def test_create_schema_parent_is_optional(self):
        # A folder at the top: no parent.
        self.assertIsNone(DocumentFolderCreateSchema(name="Inbox").parent)

    @parameterized.expand([(DocumentFolderCreateSchema,), (DocumentFolderUpdateSchema,)])
    def test_path_is_on_no_write_schema(self, schema):
        # Materialized by `DocumentFolderService`, never written by a client.
        self.assertNotIn("parent_path", schema.model_fields)

    @parameterized.expand(
        [
            # `ULID` rather than `str`: a malformed id is refused instead of
            # silently matching nothing.
            ("id not a ulid", {"id": "council"}, "id"),
            ("parent not a ulid", {"parent": "archives"}, "parent"),
            ("root not a ulid", {"root": "archives"}, "root"),
        ]
    )
    def test_filter_schema_invalid(self, label, payload, field):
        with self.assertRaises(PydanticValidationError) as ctx:
            DocumentFolderFilterSchema(**payload)

        self.assertEqual([error["loc"][0] for error in ctx.exception.errors()], [field])
