from django.test import SimpleTestCase
from parameterized import parameterized
from pydantic import ValidationError as PydanticValidationError

from project.schemas import ProjectCreateSchema, ProjectGenerateSchema, ProjectUpdateSchema


class ProjectSchemaTest(SimpleTestCase):

    @parameterized.expand(
        [
            # The `RegexValidator` of the code becomes the pattern of the field.
            ("lower case code", ProjectCreateSchema, {"code": "ring", "name": "Quest"}, "code"),
            ("space in code", ProjectCreateSchema, {"code": "RING 2", "name": "Quest"}, "code"),
            ("code too long", ProjectCreateSchema, {"code": "A" * 51, "name": "Quest"}, "code"),
            ("code missing", ProjectCreateSchema, {"name": "Quest"}, "code"),
            ("name missing", ProjectCreateSchema, {"code": "RING"}, "name"),
            ("lower case code", ProjectGenerateSchema, {"code": "ring", "name": "Quest"}, "code"),
            ("lower case code", ProjectUpdateSchema, {"code": "ring"}, "code"),
            ("name set to null", ProjectUpdateSchema, {"name": None}, "name"),
            ("unknown status", ProjectUpdateSchema, {"status": "paused"}, "status"),
        ]
    )
    def test_schema_invalid(self, label, schema, payload, field):
        with self.assertRaises(PydanticValidationError) as ctx:
            schema(**payload)

        self.assertEqual([error["loc"][0] for error in ctx.exception.errors()], [field])

    @parameterized.expand(
        [("active",), ("status",), ("date_start",), ("date_end",), ("option_document",), ("option_budget",), ("option_task",)]
    )
    def test_generate_schema_refuses_an_unknown_key(self, name):
        # What the server owns, or an option not implemented yet: refused, not ignored.
        with self.assertRaises(PydanticValidationError) as ctx:
            ProjectGenerateSchema(code="RING", name="Quest", **{name: True})

        self.assertEqual([error["loc"][0] for error in ctx.exception.errors()], [name])

    def test_generate_schema_defaults(self):
        data = ProjectGenerateSchema(code="RING", name="Quest")

        self.assertFalse(data.option_account)
        # Left unset: `create` fills the user with its own default.
        self.assertEqual(data.model_fields_set, {"code", "name"})

    @parameterized.expand([(ProjectCreateSchema,), (ProjectGenerateSchema,), (ProjectUpdateSchema,)])
    def test_activity_is_on_no_write_schema(self, schema):
        # Archived and restored through `toggle-archive` only.
        self.assertNotIn("active", schema.model_fields)

    @parameterized.expand([(ProjectCreateSchema,), (ProjectGenerateSchema,), (ProjectUpdateSchema,)])
    def test_dates_are_on_no_write_schema(self, schema):
        # Stamped when the status moves.
        self.assertFalse({"date_start", "date_end"} & set(schema.model_fields))

    def test_status_is_not_created(self):
        # A project starts created.
        self.assertNotIn("status", ProjectCreateSchema.model_fields)

    def test_options_are_not_updated(self):
        self.assertFalse({name for name in ProjectUpdateSchema.model_fields if name.startswith("option_")})
