from django.db import models

from base.configuration import register_configuration

# The credentials of Veryfi, the OCR service reading the expenses uploaded as
# scans (`ExpenseService.upload`). Three, because its SDK needs all three: the
# client id identifies the account, the secret signs every request (HMAC), the
# API key authorizes it. Any of them unset turns the upload off (a 503).
#
# Readable through `GET /configuration/` like any parameter: whoever holds its
# read scope sees them.

register_configuration(
    "account_ocr_veryfi_client_id",
    models.CharField(
        verbose_name="Veryfi Client ID", max_length=255, null=True, blank=True,
        help_text="Client ID of the Veryfi account reading the uploaded expenses.",
    ),
)

register_configuration(
    "account_ocr_veryfi_client_secret",
    models.CharField(
        verbose_name="Veryfi Client Secret", max_length=255, null=True, blank=True,
        help_text="Client secret of the Veryfi account, signing each request.",
    ),
)

register_configuration(
    "account_ocr_veryfi_api_key",
    models.CharField(
        verbose_name="Veryfi API Key", max_length=255, null=True, blank=True,
        help_text="API key of the Veryfi account.",
    ),
)
