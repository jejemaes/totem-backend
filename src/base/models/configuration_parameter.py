from django.db import models

from base import choices
from core.orm.fields import ULIDField

__all__ = ["ConfigurationParameter"]


class ConfigurationParameter(models.Model):
    """The stored value of a parameter declared in `base.configuration`.

    One row per parameter that was ever written; a parameter never written has no
    row and reads as its default. The registry, not this table, says what a
    parameter is: `field_type` and `related_model` are a copy of what it said at
    the last write, kept to tell a stale row from a current one when an app
    changes the field of a parameter.
    """

    id = ULIDField("ID", primary_key=True)
    key = models.CharField(
        "Key", max_length=128, unique=True, help_text="Name of the parameter, as registered by its app."
    )
    value = models.TextField(
        "Value", null=True, blank=True, help_text="JSON of the value. NULL when the value is explicitly empty."
    )
    field_type = models.CharField(
        "Field Type", max_length=16, choices=choices.ConfigurationFieldType.choices,
        help_text="Kind of value, deduced from the registered field at the last write.",
    )
    related_model = models.CharField(
        "Related Model", max_length=128, null=True, blank=True, default=None,
        help_text="Label of the target model of a relation (`app.model`), NULL otherwise.",
    )

    class Meta:
        verbose_name = "Configuration Parameter"
        verbose_name_plural = "Configuration Parameters"

    def __str__(self):
        return self.key
