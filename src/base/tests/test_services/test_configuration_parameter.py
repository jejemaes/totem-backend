import datetime
import decimal

from asgiref.sync import async_to_sync
from django.db.models import Q
from django.test import TestCase
from parameterized import parameterized

from base.models import ConfigurationParameter
from base.schemas import get_configuration_schemas
from base.services import ConfigurationParameterService
from core.services.exceptions import ServiceValidationMultiError
from core.testing import ServiceTestCaseMixin
from core.tests.computed_app.config import DEFAULT_VALUES
from core.tests.computed_app.models import Category, Order, Tag
from user.access_policy import BaseRule
from user.models import User, UserRole

_ConfigurationSchema, ConfigurationUpdateSchema, _ConfigurationQuerySchema = get_configuration_schemas()

CATEGORY_SHIRE_ID = 1
CATEGORY_MORDOR_ID = 2
TAG_RING_ID = 1
TAG_SWORD_ID = 2
ORDER_ID = "01JFZ8T3G1B2C3D4E5F6G7H8J9"


class ConfigurationVisibleCategoriesRule(BaseRule):
    """Test rule scoping `Category`, which the test app gives none.

    Harmless for the rest of the suite: a rule only applies to the roles naming
    its identifier, and only this module's role does.
    """

    identifier: str = "test_configuration_visible_categories"
    model = Category
    name = "Visible categories only"
    operations = ["read"]

    def scope_filter(self, context) -> Q:
        return Q(name="Shire")


class ConfigurationParameterServiceTest(ServiceTestCaseMixin, TestCase):
    """`ConfigurationParameterService`: read and partial write of the parameters
    declared by the test app (`core.tests.computed_app.config`).

    No rule is registered for `ConfigurationParameter` itself, so there is no
    `*_access_rules` test of the parameters; the rules of a relation's target are
    tested, since a relation resolves through its service.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Category.objects.bulk_create([
            Category(id=CATEGORY_SHIRE_ID, name="Shire"),
            Category(id=CATEGORY_MORDOR_ID, name="Mordor"),
        ])
        Tag.objects.bulk_create([Tag(id=TAG_RING_ID, name="Ring"), Tag(id=TAG_SWORD_ID, name="Sword")])
        Order.objects.create(id=ORDER_ID, label="Fellowship")

        cls.role = UserRole.objects.create(id="TEST_CONFIGURATION", name="Role Test (Configuration)")
        cls.user_frodon = User.objects.create(username="frodon@lacomte.com", email="frodon@lacomte.com")
        cls.user_frodon.roles.set([cls.role])

    def setUp(self):
        super().setUp()
        self.service = self.get_service(ConfigurationParameterService, user=self.user_frodon)

    # ------------------------------------------
    # Read
    # ------------------------------------------

    def test_read_default_values(self):
        # The roles of the acting user, for the access rules, then the values.
        with self.assertNumQueries(2):
            values = async_to_sync(self.service.read_values)()

        self.assertEqual(self.own_values(values), DEFAULT_VALUES)
        self.assertEqual(list(values), sorted(values))

    def test_read_stored_values(self):
        self.store("test_label", '"Mordor"', "string")
        self.store("test_rate", '"3.50"', "decimal")
        self.store("test_mode", None, "string")
        self.store("test_category", str(CATEGORY_SHIRE_ID), "many2one", "computed_app.category")
        self.store("test_tags", f'["{TAG_RING_ID}"]', "many2many", "computed_app.tag")

        # The roles, the values, then one query per relation holding a value.
        with self.assertNumQueries(4):
            values = async_to_sync(self.service.read_values)()

        self.assertEqual(self.own_values(values), {
            **DEFAULT_VALUES,
            "test_label": "Mordor",
            "test_rate": decimal.Decimal("3.50"),
            "test_category": CATEGORY_SHIRE_ID,
            "test_tags": [str(TAG_RING_ID)],
        })

    @parameterized.expand(
        [
            ("one", ["test_limit"], {"test_limit": 9}),
            ("two", ["test_limit", "test_enabled"], {"test_limit": 9, "test_enabled": False}),
            ("unknown is ignored", ["test_limit", "sauron"], {"test_limit": 9}),
            ("none", [], {}),
        ]
    )
    def test_read_keys(self, label, keys, expected):
        values = async_to_sync(self.service.read_values)(keys)

        self.assertEqual(values, expected)

    @parameterized.expand(
        [
            ("another field type", "test_limit", '"nine"', "string", None),
            ("another related model", "test_category", '"BE"', "many2one", "base.country"),
        ]
    )
    def test_read_stale_value(self, label, key, text, field_type, related_model):
        self.store(key, text, field_type, related_model)

        with self.assertLogs("base.services", "WARNING"):
            values = async_to_sync(self.service.read_values)([key])

        self.assertEqual(values, {key: DEFAULT_VALUES[key]})

    def test_read_deleted_relation(self):
        self.store("test_category", "999", "many2one", "computed_app.category")
        self.store("test_tags", f'["{TAG_RING_ID}", "999"]', "many2many", "computed_app.tag")

        values = async_to_sync(self.service.read_values)(["test_category", "test_tags"])

        self.assertEqual(values, {"test_category": None, "test_tags": [str(TAG_RING_ID)]})

    @parameterized.expand(
        [
            ("no rule", [], CATEGORY_MORDOR_ID),
            ("rule hides it", ["test_configuration_visible_categories"], None),
        ]
    )
    def test_read_relation_access_rules(self, label, rules, expected):
        self.store("test_category", str(CATEGORY_MORDOR_ID), "many2one", "computed_app.category")
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ConfigurationParameterService, user=self.user_frodon)

        values = async_to_sync(service.read_values)(["test_category"])

        self.assertEqual(values, {"test_category": expected})

    # ------------------------------------------
    # Update
    # ------------------------------------------

    @parameterized.expand(
        [
            ("string", {"test_label": "Mordor"}, ("Mordor", '"Mordor"', "string", None)),
            ("choice", {"test_mode": "ring"}, ("ring", '"ring"', "string", None)),
            ("null", {"test_mode": None}, (None, None, "string", None)),
            ("int", {"test_limit": 42}, (42, "42", "int", None)),
            ("bool", {"test_enabled": True}, (True, "true", "bool", None)),
            ("decimal", {"test_rate": "3.5"}, (decimal.Decimal("3.5"), '"3.5"', "decimal", None)),
            (
                "date", {"test_start_date": "3019-03-25"},
                (datetime.date(3019, 3, 25), '"3019-03-25"', "date", None),
            ),
            (
                "many2one", {"test_category": CATEGORY_SHIRE_ID},
                (CATEGORY_SHIRE_ID, "1", "many2one", "computed_app.category"),
            ),
            (
                "many2one, ULID pk", {"test_order": ORDER_ID},
                (ORDER_ID, f'"{ORDER_ID}"', "many2one", "computed_app.order"),
            ),
            (
                "many2many, repeated pk", {"test_tags": ["2", "1", "2"]},
                (["2", "1"], '["2","1"]', "many2many", "computed_app.tag"),
            ),
        ]
    )
    def test_update(self, label, payload, expected):
        (key,) = payload
        value, text, field_type, related_model = expected

        values = async_to_sync(self.service.update_values)(ConfigurationUpdateSchema(**payload))

        self.assertEqual(self.own_values(values), {**DEFAULT_VALUES, key: value})
        row = ConfigurationParameter.objects.get()
        self.assertEqual(
            (row.key, row.value, row.field_type, row.related_model), (key, text, field_type, related_model)
        )

    def test_update_partial(self):
        self.store("test_label", '"Mordor"', "string")

        values = async_to_sync(self.service.update_values)(ConfigurationUpdateSchema(test_limit=42))

        self.assertEqual(values["test_label"], "Mordor")
        self.assertEqual(values["test_limit"], 42)
        self.assertEqual(
            dict(ConfigurationParameter.objects.values_list("key", "value")),
            {"test_label": '"Mordor"', "test_limit": "42"},
        )

    def test_update_existing_row(self):
        self.store("test_limit", '"nine"', "string")
        row_id = ConfigurationParameter.objects.get().id

        async_to_sync(self.service.update_values)(ConfigurationUpdateSchema(test_limit=42))

        # Upserted in place: same row, and its stale type rewritten.
        row = ConfigurationParameter.objects.get()
        self.assertEqual((row.id, row.value, row.field_type), (row_id, "42", "int"))

    def test_update_nothing(self):
        with self.assertNumQueries(2):  # the roles and the values returned, no write
            values = async_to_sync(self.service.update_values)(ConfigurationUpdateSchema())

        self.assertEqual(self.own_values(values), DEFAULT_VALUES)
        self.assertFalse(ConfigurationParameter.objects.exists())

    @parameterized.expand(
        [
            ("unknown many2one", {"test_category": 999}, ["test_category"]),
            ("unknown many2many", {"test_tags": ["1", "999"]}, ["test_tags"]),
            ("malformed ULID", {"test_order": "not-a-ulid"}, ["test_order"]),
            (
                "all or nothing",
                {"test_label": "Mordor", "test_category": 999, "test_tags": ["999"]},
                ["test_category", "test_tags"],
            ),
        ]
    )
    def test_update_invalid(self, label, payload, fields):
        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.update_values)(ConfigurationUpdateSchema(**payload))

        self.assertEqual(list(ctx.exception.dict()), [0])
        self.assertEqual(set(ctx.exception.dict()[0]), set(fields))
        self.assertFalse(ConfigurationParameter.objects.exists())

    @parameterized.expand(
        [
            ("validator", {"test_limit": 101}),
            ("choice", {"test_mode": "staff"}),
            ("null into a non nullable column", {"test_limit": None}),
            ("null into a non nullable relation", {"test_order": None}),
        ]
    )
    def test_update_invalid_past_the_schema(self, label, payload):
        """What the schema refuses, refused by the service too.

        `model_construct` skips the validation of pydantic, as a caller holding a
        schema built some other way would: the field rules must not rest on the API
        boundary alone.
        """
        data = ConfigurationUpdateSchema.model_construct(**payload)

        with self.assertRaises(ServiceValidationMultiError) as ctx:
            async_to_sync(self.service.update_values)(data)

        self.assertEqual(list(ctx.exception.dict()), [0])
        self.assertEqual(set(ctx.exception.dict()[0]), set(payload))
        self.assertFalse(ConfigurationParameter.objects.exists())

    def test_update_refuses_a_dict(self):
        with self.assertRaises(TypeError):
            async_to_sync(self.service.update_values)({"test_limit": 42})

        self.assertFalse(ConfigurationParameter.objects.exists())

    @parameterized.expand(
        [
            ("no rule", [], True),
            ("rule hides it", ["test_configuration_visible_categories"], False),
        ]
    )
    def test_update_relation_access_rules(self, label, rules, accepted):
        self.role.rules = rules
        self.role.save()
        service = self.get_service(ConfigurationParameterService, user=self.user_frodon)
        data = ConfigurationUpdateSchema(test_category=CATEGORY_MORDOR_ID)

        if accepted:
            async_to_sync(service.update_values)(data)
        else:
            with self.assertRaises(ServiceValidationMultiError) as ctx:
                async_to_sync(service.update_values)(data)
            self.assertEqual(list(ctx.exception.dict()[0]), ["test_category"])

        self.assertEqual(ConfigurationParameter.objects.exists(), accepted)

    # ------------------------------------------
    # Utils
    # ------------------------------------------

    def own_values(self, values):
        """`values` restricted to the parameters of the test app: the other apps
        installed register parameters of their own."""
        return {key: value for key, value in values.items() if key in DEFAULT_VALUES}

    def store(self, key, value, field_type, related_model=None):
        ConfigurationParameter.objects.create(
            key=key, value=value, field_type=field_type, related_model=related_model
        )
