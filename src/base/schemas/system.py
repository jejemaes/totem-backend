from ninja import Schema

__all__ = ["SystemSchema"]


class SystemSchema(Schema):
    """ What the deployment is set up with: flags only, never the secrets behind them. """
    vat_api_setup: bool
