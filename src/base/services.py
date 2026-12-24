import logging
import typing as t

from django.core import exceptions
from pydantic import BaseModel

from core.services import ReadMixin, ServiceBase, ServiceValidationError, ServiceValidationMultiError
from core.services.base import validate_field_value
from base.configuration import ConfigurationRegistry, configuration_registry
from base.models import ConfigurationParameter, Country
from base.schemas import get_configuration_schemas

_logger = logging.getLogger(__name__)


class CountryService(ReadMixin, ServiceBase[Country]):
    """Read-only: countries come from the system fixture, no controller writes them."""


class ConfigurationParameterService(ServiceBase[ConfigurationParameter]):
    """The values of the parameters declared in `base.configuration`.

    No CRUD mixin: a row is created by the first write of its parameter and never
    deleted, so the surface is a read and a partial write of all the parameters
    at once, keyed by parameter name rather than by pk.
    """

    registry: ConfigurationRegistry = configuration_registry

    async def read_values(self, keys: t.Optional[t.Iterable[str]] = None) -> t.Dict[str, t.Any]:
        """`{name: value}` of the parameters named in `keys`, all of them by default.

        One query for the values, plus one per relational parameter holding a
        value: a relation reads through the service of its target, so a record
        deleted since, or out of the acting user's reach, reads as unset rather
        than as a pk the client cannot resolve.
        """
        definitions = self.registry.get_all()
        if keys is not None:
            definitions = {name: definitions[name] for name in keys if name in definitions}

        queryset = await self.apply_access_rules(self.get_queryset(), "read")
        rows = {row.key: row async for row in queryset.filter(key__in=list(definitions))}

        values = {}
        for name, definition in definitions.items():
            row = rows.get(name)
            if row is None:
                values[name] = definition.get_default()
            elif row.field_type != definition.field_type or row.related_model != definition.related_model:
                # Written under another field: the text may not even decode. Read as
                # never written until the next write replaces it.
                _logger.warning(
                    "Configuration parameter %r is stored as %s(%s) but registered as %s(%s): ignored.",
                    name, row.field_type, row.related_model, definition.field_type, definition.related_model,
                )
                values[name] = definition.get_default()
            else:
                values[name] = definition.decode(row.value)

        for name, definition in definitions.items():
            value = values[name]
            if not definition.field.is_relation or not value:
                continue
            pks = value if definition.field.many_to_many else [value]
            found = await self._resolve_relation(definition.field, pks)
            if definition.field.many_to_many:
                values[name] = [pk for pk in pks if pk in found]
            else:
                values[name] = value if value in found else None

        return values

    async def update_values(self, data: BaseModel) -> t.Dict[str, t.Any]:
        """Write the parameters set in `data`, and return all the values.

        All or nothing: every value is validated before anything is written, and the
        errors are reported together, under the index `0` of the single payload as
        `to_internal_values` does.
        """
        _read_schema, update_schema, _query_schema = get_configuration_schemas(self.registry)
        values = self._input_values(data, update_schema, exclude_unset=True)

        error = ServiceValidationError({})
        for name, value in values.items():
            definition = self.registry.get(name)
            field = definition.field
            try:
                validate_field_value(field, value)
            except exceptions.ValidationError as exc:
                error.add_message(exc.messages, key=name)
                continue

            if field.is_relation and value:
                if field.many_to_many:
                    value = values[name] = list(dict.fromkeys(value))
                pks = value if field.many_to_many else [value]
                # Through the target's service, as any relation: existence and
                # visibility, told apart from neither (see `RelationNotFound`).
                found = await self._resolve_relation(field, pks)
                invalid = [pk for pk in pks if pk not in found]
                if invalid:
                    error.add_message(
                        f"Invalid value(s) for field '{name}': {','.join(str(pk) for pk in invalid)}",
                        key=name,
                    )

        if error:
            raise ServiceValidationMultiError({0: error}, code="invalid_data")

        if values:
            rows = []
            for name, value in values.items():
                definition = self.registry.get(name)
                rows.append(ConfigurationParameter(
                    key=name,
                    value=definition.encode(value),
                    field_type=definition.field_type,
                    related_model=definition.related_model,
                ))
            # One upsert: `bulk_create` like every service write, and a single
            # statement needs no transaction to be all or nothing. The type columns
            # are rewritten too, which is what heals a row left stale by a change of
            # field.
            await ConfigurationParameter.objects.abulk_create(
                rows,
                update_conflicts=True,
                unique_fields=["key"],
                update_fields=["value", "field_type", "related_model"],
            )

        return await self.read_values()
