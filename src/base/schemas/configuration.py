import functools
import typing as t

from ninja import Schema
from pydantic import ConfigDict, Field, create_model

from base.configuration import ConfigurationRegistry, configuration_registry
from core.schemas.fields import convert_db_field
from core.schemas.types import DelimiterList, MultiChoices

__all__ = ["get_configuration_schemas"]


# ----------------------------------------------------
# Configuration Schemas
# ----------------------------------------------------


@functools.cache
def get_configuration_schemas(
    registry: ConfigurationRegistry = configuration_registry,
) -> t.Tuple[t.Type[Schema], t.Type[Schema], t.Type[Schema]]:
    """`(ConfigurationSchema, ConfigurationUpdateSchema, ConfigurationQuerySchema)`,
    one field per parameter of `registry`, and freezes it.

    Built on first call rather than at import, since this module is star-imported
    by `base.schemas` long before the `config` modules are discovered. The first
    call is the import of `base.api.configuration`, during the `api` autodiscovery
    that `CoreConfig.ready()` runs after the `config` one. Cached, so the service
    and the controller validate against the very same classes.

    `pydantic.create_model` rather than `core.schemas.factory.create_schema`, which
    selects its fields on a model and these fields belong to none; each field still
    goes through `convert_db_field`, as the fields of every model schema do.
    """
    registry.freeze()

    read_fields = {}
    update_fields = {}
    for name, definition in registry.get_all().items():
        python_type, field_info = convert_db_field(definition.field, optional=True)
        # Omittable, nullable only if the field is: the same body as the update
        # schema of any model.
        update_fields[name] = (python_type, field_info)
        # Every parameter may read as null, whatever its field says: one never
        # written that has no default, or a relation whose record is gone.
        read_type = python_type if definition.field.many_to_many else t.Optional[python_type]
        read_fields[name] = (read_type, field_info)

    configuration_schema = create_model("ConfigurationSchema", __base__=Schema, **read_fields)
    configuration_update_schema = create_model("ConfigurationUpdateSchema", __base__=Schema, **update_fields)
    return configuration_schema, configuration_update_schema, _build_query_schema(list(read_fields))


def _build_query_schema(names: t.List[str]) -> t.Type[Schema]:
    """The `?fields=` of the read: the parameters to return, all by default.

    Typed as the `?fields=` of a list route (`core.api.query_fields`), whose
    decorator itself cannot serve: its wrapper drops the controller instance of a
    hand-written route. No field at all for an empty registry, since `MultiChoices`
    refuses empty choices.
    """
    if not names:
        return create_model("ConfigurationQuerySchema", __base__=Schema)

    quoted_names = ",".join(f"`{name}`" for name in names)

    class ConfigurationQuerySchema(Schema):
        # The default too is split into a list, as a value a client sends would be.
        model_config = ConfigDict(validate_default=True)

        fields: t.Annotated[str, DelimiterList(delimiter=","), MultiChoices(choices=names)] = Field(
            ",".join(names),
            description=f"Comma separated list of parameters. Possible values are {quoted_names}.",
        )

    return ConfigurationQuerySchema


# Not written: create and filter schemas. A parameter is created by its first
# write and never deleted, and the only filter is the `?fields=` of the read.
