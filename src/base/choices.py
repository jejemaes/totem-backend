from django.db import models


class FileReferencePrivacy(models.TextChoices):
    PUBLIC = 'public', 'Public'
    PRIVATE = 'private', 'Private'


class CurrencyCode(models.TextChoices):
    """ISO 4217 codes of the currencies an amount may be expressed in."""

    EUR = "EUR", "Euro"
    USD = "USD", "US Dollar"


class ConfigurationFieldType(models.TextChoices):
    """The kind of value a configuration parameter holds, deduced from its field."""

    STRING = "string", "String"
    INT = "int", "Integer"
    FLOAT = "float", "Float"
    DECIMAL = "decimal", "Decimal"
    BOOL = "bool", "Boolean"
    DATE = "date", "Date"
    DATETIME = "datetime", "Datetime"
    TIME = "time", "Time"
    JSON = "json", "JSON"
    MANY2ONE = "many2one", "Many2one"
    MANY2MANY = "many2many", "Many2many"
