from ninja import Schema

from base.choices import CurrencyCode

__all__ = ["SystemSchema"]


class SystemSchema(Schema):
    """ What the deployment is set up with: flags and defaults, never the secrets behind them. """
    vat_api_setup: bool
    default_currency: CurrencyCode
