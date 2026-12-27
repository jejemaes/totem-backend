from django.db import models

from base.choices import CurrencyCode
from base.configuration import register_configuration

# Not nullable: a deployment always has a currency to propose. Also read by any
# authenticated user through `GET /system/`, which needs no configuration scope.

register_configuration(
    "base_default_currency",
    models.CharField(
        verbose_name="Default Currency", max_length=3, choices=CurrencyCode.choices, default=CurrencyCode.EUR,
        help_text="Currency proposed for a new amount (ISO 4217 code).",
    ),
)
