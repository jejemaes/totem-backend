"""Configuration parameters: the settings each app declares, stored key/value.

An app declares its parameters in a `config.py` module, autodiscovered by
`core.apps.CoreConfig.ready()` before the `api` modules:

    from django.db import models
    from base.configuration import register_configuration

    register_configuration(
        "contact_default_country",
        models.ForeignKey("base.Country", verbose_name="Default Country", null=True, blank=True, on_delete=models.SET_NULL),
    )

The field is a django field bound to no model. It is the single description of
the parameter: its type, its default, its validators and choices, and the
pydantic type of the API, converted by the same `convert_db_field` as every
model schema.

The registry is the source of truth for the *type* of a parameter; the table
`ConfigurationParameter` only holds the values, as JSON text. Rejected
alternative: one singleton model per app, which costs a migration, a service and
a controller for every setting added.
"""

import typing as t
from enum import Enum

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from ninja import Schema
from pydantic import TypeAdapter
from pydantic_core import to_json

from base.choices import ConfigurationFieldType
from core.schemas.fields import _unwrap_optional, convert_db_field

__all__ = [
    "ConfigurationRegistry",
    "configuration_registry",
    "register_configuration",
]


# Order matters: a subclass before its parent (a `DateTimeField` is a
# `DateField`, an `EmailField` a `CharField`).
FIELD_TYPES = [
    (models.OneToOneField, None),  # a parameter cannot be the one of a record
    (models.ForeignKey, ConfigurationFieldType.MANY2ONE),
    (models.ManyToManyField, ConfigurationFieldType.MANY2MANY),
    (models.BooleanField, ConfigurationFieldType.BOOL),
    (models.AutoField, None),  # a generated value, nothing to configure
    (models.IntegerField, ConfigurationFieldType.INT),
    (models.FloatField, ConfigurationFieldType.FLOAT),
    (models.DecimalField, ConfigurationFieldType.DECIMAL),
    (models.DateTimeField, ConfigurationFieldType.DATETIME),
    (models.DateField, ConfigurationFieldType.DATE),
    (models.TimeField, ConfigurationFieldType.TIME),
    (models.JSONField, ConfigurationFieldType.JSON),
    (models.CharField, ConfigurationFieldType.STRING),
    (models.TextField, ConfigurationFieldType.STRING),
]


class ConfigurationParameterDefinition:
    """A registered parameter: its field, and how its value travels as text."""

    def __init__(self, name: str, field: models.Field, field_type: str):
        self.name = name
        self.field = field
        self.field_type = field_type
        self.related_model = field.related_model._meta.label_lower if field.is_relation else None

        # The type of the API, converted once: what a stored value is read back
        # into. A relation is its target's pk, or a list of pks.
        python_type, _ = convert_db_field(field)
        self._adapter = TypeAdapter(_unwrap_optional(python_type))

    def encode(self, value: t.Any) -> t.Optional[str]:
        """The text stored for `value`: JSON, NULL for `None`.

        JSON rather than a table of `str()`/parse per field type, which would get
        dates, decimals and lists wrong one at a time. Serialized as it comes and
        not through the adapter: a field with `choices` converts to an `Enum` built
        anew by each conversion, so the member a schema hands over is never one of
        the adapter's own.
        """
        if value is None:
            return None
        return to_json(value).decode()

    def decode(self, text: t.Optional[str]) -> t.Any:
        """The value stored as `text`, typed by the field: a `Decimal`, a `date`...

        A choice comes back as its plain value, for the same reason as in `encode`:
        the schema rendering it validates against an `Enum` of its own.
        """
        if text is None:
            return None
        value = self._adapter.validate_json(text)
        return value.value if isinstance(value, Enum) else value

    def get_default(self) -> t.Any:
        """The value of the parameter when nothing is stored.

        `Field.get_default()` returns `""` for a field with no default that
        accepts empty strings, which is not a value nobody chose: only a declared
        default counts.
        """
        if self.field.has_default():
            return self.field.get_default()
        if self.field.many_to_many:
            return []
        return None


class ConfigurationRegistry:
    """The parameters declared by every app, keyed by name.

    Frozen once the API schemas are built from it (`base.schemas.configuration`):
    a parameter registered later would be storable by no route and readable by no
    schema, the same trap as a `choices` callable reading a registry filled after
    the `api` autodiscovery. A class rather than module globals so the tests can
    exercise a registry of their own.
    """

    def __init__(self):
        self._definitions: t.Dict[str, ConfigurationParameterDefinition] = {}
        self._frozen = False

    def register(self, name: str, field: models.Field) -> ConfigurationParameterDefinition:
        if self._frozen:
            raise ImproperlyConfigured(
                f"Configuration parameter {name!r} registered after the API schemas were built. "
                f"Declare it in the `config.py` of its app."
            )
        # The name is a field of the API schemas and a value of `?fields=`: a python
        # identifier, no pydantic private attribute, nothing a schema already has.
        if not name.isidentifier() or name.startswith("_") or hasattr(Schema, name):
            raise ImproperlyConfigured(f"{name!r} is not a valid configuration parameter name.")
        if name in self._definitions:
            raise ImproperlyConfigured(f"The configuration parameter {name!r} is already registered.")
        if getattr(field, "model", None) is not None:
            raise ImproperlyConfigured(
                f"Configuration parameter {name!r}: the field must not belong to a model."
            )

        field_type = next((ftype for klass, ftype in FIELD_TYPES if isinstance(field, klass)), None)
        if field_type is None:
            raise ImproperlyConfigured(
                f"Configuration parameter {name!r}: {type(field).__name__} is not supported."
            )

        field.set_attributes_from_name(name)
        if field.is_relation and isinstance(field.remote_field.model, str):
            # A field bound to no model never goes through `contribute_to_class`,
            # which is what resolves a lazy reference: `related_model` would stay a
            # string, and the converter reads the target's pk from it.
            field.remote_field.model = apps.get_model(field.remote_field.model)

        definition = ConfigurationParameterDefinition(name, field, field_type)
        self._definitions[name] = definition
        return definition

    def freeze(self) -> None:
        self._frozen = True

    def get(self, name: str) -> t.Optional[ConfigurationParameterDefinition]:
        return self._definitions.get(name)

    def get_all(self) -> t.Dict[str, ConfigurationParameterDefinition]:
        """Every parameter, ordered by name so the schemas and a listing are stable."""
        return {name: self._definitions[name] for name in sorted(self._definitions)}


configuration_registry = ConfigurationRegistry()


def register_configuration(name: str, field: models.Field) -> None:
    configuration_registry.register(name, field)
