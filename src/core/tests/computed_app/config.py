"""Configuration parameters of the test app, one per kind of field.

Here because a `config` module is only discovered in an installed app, and the
registry is frozen once the API schemas are built: the tests of
`base.configuration` cannot register a parameter of their own once the suite
runs. This app is never installed outside the test runner, so none of these is
ever part of a real deployment.

A nullable one is `blank=True` too, as on a model: django refuses `None` as
blank otherwise.
"""

from django.core.validators import MaxValueValidator
from django.db import models

from base.configuration import register_configuration

register_configuration(
    "test_label", models.CharField("Label", max_length=16, blank=True, default="Fellowship")
)
register_configuration(
    "test_mode",
    models.CharField("Mode", max_length=8, choices=[("ring", "Ring"), ("sword", "Sword")], null=True, blank=True),
)
register_configuration(
    "test_limit", models.IntegerField("Limit", default=9, validators=[MaxValueValidator(100)])
)
register_configuration("test_enabled", models.BooleanField("Enabled", default=False))
register_configuration(
    "test_rate", models.DecimalField("Rate", max_digits=5, decimal_places=2, null=True, blank=True)
)
register_configuration("test_start_date", models.DateField("Start Date", null=True, blank=True))
register_configuration(
    "test_category",
    models.ForeignKey("computed_app.Category", verbose_name="Category", null=True, blank=True, on_delete=models.SET_NULL),
)
register_configuration(
    "test_tags", models.ManyToManyField("computed_app.Tag", verbose_name="Tags", blank=True)
)
register_configuration(
    "test_order",
    models.ForeignKey("computed_app.Order", verbose_name="Order", on_delete=models.CASCADE),
)

# The values the tests expect when nothing is stored.
DEFAULT_VALUES = {
    "test_label": "Fellowship",
    "test_mode": None,
    "test_limit": 9,
    "test_enabled": False,
    "test_rate": None,
    "test_start_date": None,
    "test_category": None,
    "test_tags": [],
    "test_order": None,
}
