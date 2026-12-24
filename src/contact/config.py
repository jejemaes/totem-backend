from django.db import models

from base.configuration import register_configuration

register_configuration(
    "contact_default_country",
    models.ForeignKey(
        "base.Country",
        verbose_name="Default Country",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        help_text="Country proposed for a new contact.",
    ),
)
