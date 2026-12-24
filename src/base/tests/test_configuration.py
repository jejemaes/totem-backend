import datetime
import decimal

from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.test import SimpleTestCase
from parameterized import parameterized

from base.configuration import ConfigurationRegistry, configuration_registry
from base.models import Country
from base.schemas import get_configuration_schemas
from core.tests.computed_app.config import DEFAULT_VALUES
from core.tests.computed_app.models import Category, Tag


class ConfigurationRegistryTest(SimpleTestCase):
    """`ConfigurationRegistry`: what a parameter may be, and how its value travels.

    Each test builds a registry of its own: the global one is frozen as soon as the
    configuration controller is imported, i.e. before any test runs.
    """

    # ------------------------------------------
    # Register
    # ------------------------------------------

    @parameterized.expand(
        [
            ("string", models.CharField(max_length=8), "string", None),
            ("email", models.EmailField(), "string", None),
            ("text", models.TextField(), "string", None),
            ("int", models.IntegerField(), "int", None),
            ("positive int", models.PositiveIntegerField(), "int", None),
            ("float", models.FloatField(), "float", None),
            ("decimal", models.DecimalField(max_digits=5, decimal_places=2), "decimal", None),
            ("bool", models.BooleanField(), "bool", None),
            ("date", models.DateField(), "date", None),
            ("datetime", models.DateTimeField(), "datetime", None),
            ("time", models.TimeField(), "time", None),
            ("json", models.JSONField(), "json", None),
            ("many2one by label", models.ForeignKey("base.Country", on_delete=models.CASCADE), "many2one", "base.country"),
            ("many2one by class", models.ForeignKey(Category, on_delete=models.CASCADE), "many2one", "computed_app.category"),
            ("many2many", models.ManyToManyField("computed_app.Tag"), "many2many", "computed_app.tag"),
        ]
    )
    def test_register(self, label, field, field_type, related_model):
        registry = ConfigurationRegistry()

        definition = registry.register("gandalf", field)

        self.assertEqual(definition.field_type, field_type)
        self.assertEqual(definition.related_model, related_model)
        self.assertEqual(field.name, "gandalf")
        self.assertEqual(field.verbose_name, "gandalf")
        if related_model:
            # Resolved to the class, as `contribute_to_class` would have.
            self.assertEqual(field.related_model._meta.label_lower, related_model)
        self.assertEqual(list(registry.get_all()), ["gandalf"])

    @parameterized.expand(
        [
            ("starts with a digit", "1ring"),
            ("dash", "one-ring"),
            ("dot", "contact.country"),
            ("private", "_ring"),
            ("pydantic attribute", "model_config"),
            ("schema method", "dict"),
        ]
    )
    def test_register_invalid_name(self, label, name):
        registry = ConfigurationRegistry()

        with self.assertRaises(ImproperlyConfigured):
            registry.register(name, models.CharField(max_length=8))

        self.assertEqual(registry.get_all(), {})

    def test_register_twice(self):
        registry = ConfigurationRegistry()
        registry.register("gandalf", models.CharField(max_length=8))

        with self.assertRaisesMessage(ImproperlyConfigured, "already registered"):
            registry.register("gandalf", models.IntegerField())

        self.assertEqual(registry.get("gandalf").field_type, "string")

    @parameterized.expand(
        [
            ("one to one", models.OneToOneField("base.Country", on_delete=models.CASCADE)),
            ("auto", models.AutoField(primary_key=True)),
            ("file", models.FileField()),
            ("uuid", models.UUIDField()),
        ]
    )
    def test_register_unsupported_field(self, label, field):
        registry = ConfigurationRegistry()

        with self.assertRaisesMessage(ImproperlyConfigured, "is not supported"):
            registry.register("gandalf", field)

    def test_register_field_of_a_model(self):
        registry = ConfigurationRegistry()

        with self.assertRaisesMessage(ImproperlyConfigured, "must not belong to a model"):
            registry.register("gandalf", Country._meta.get_field("name"))

    def test_register_after_freeze(self):
        registry = ConfigurationRegistry()
        registry.freeze()

        with self.assertRaisesMessage(ImproperlyConfigured, "after the API schemas were built"):
            registry.register("gandalf", models.CharField(max_length=8))

    def test_global_registry_is_frozen(self):
        # Frozen by the import of the configuration controller, during startup.
        with self.assertRaises(ImproperlyConfigured):
            configuration_registry.register("gandalf", models.CharField(max_length=8))

    # ------------------------------------------
    # Encode / Decode
    # ------------------------------------------

    @parameterized.expand(
        [
            ("string", models.CharField(max_length=16), "Mordor", '"Mordor"'),
            ("int", models.IntegerField(), 9, "9"),
            ("bool", models.BooleanField(), True, "true"),
            ("decimal", models.DecimalField(max_digits=5, decimal_places=2), decimal.Decimal("3.50"), '"3.50"'),
            ("date", models.DateField(), datetime.date(3019, 3, 25), '"3019-03-25"'),
            ("json", models.JSONField(), {"rings": [1, 9]}, '{"rings":[1,9]}'),
            ("many2one, str pk", models.ForeignKey("base.Country", on_delete=models.CASCADE), "BE", '"BE"'),
            ("many2one, int pk", models.ForeignKey(Category, on_delete=models.CASCADE), 3, "3"),
            ("many2many", models.ManyToManyField(Tag), ["1", "2"], '["1","2"]'),
            ("none", models.CharField(max_length=16, null=True), None, None),
        ]
    )
    def test_encode_decode(self, label, field, value, text):
        definition = ConfigurationRegistry().register("gandalf", field)

        self.assertEqual(definition.encode(value), text)
        self.assertEqual(definition.decode(text), value)

    @parameterized.expand(
        [
            ("declared default", models.IntegerField(default=9), 9),
            ("callable default", models.JSONField(default=dict), {}),
            ("no default, string", models.CharField(max_length=8), None),
            ("no default, many2one", models.ForeignKey(Category, on_delete=models.CASCADE), None),
            ("no default, many2many", models.ManyToManyField(Tag), []),
        ]
    )
    def test_get_default(self, label, field, expected):
        definition = ConfigurationRegistry().register("gandalf", field)

        self.assertEqual(definition.get_default(), expected)


class ConfigurationSchemaTest(SimpleTestCase):
    """The schemas built from the registry: one field per parameter."""

    def test_schemas_fields(self):
        read_schema, update_schema, query_schema = get_configuration_schemas()

        # The parameters of the test app among them; other apps register their own.
        self.assertLessEqual(set(DEFAULT_VALUES), set(read_schema.model_fields))
        self.assertEqual(set(update_schema.model_fields), set(read_schema.model_fields))
        self.assertEqual(query_schema().fields, sorted(read_schema.model_fields))
        # Every field is omittable from a body.
        self.assertEqual(update_schema().model_dump(exclude_unset=True), {})

    def test_schemas_are_cached(self):
        self.assertIs(get_configuration_schemas(), get_configuration_schemas())

    def test_empty_registry(self):
        read_schema, update_schema, query_schema = get_configuration_schemas(ConfigurationRegistry())

        self.assertEqual(read_schema.model_fields, {})
        self.assertEqual(update_schema.model_fields, {})
        self.assertEqual(query_schema.model_fields, {})
