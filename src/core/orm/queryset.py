import typing as t

from dict_deep import deep_set
from django.db.models import F, Model, Prefetch, QuerySet
from django.db.models.constants import LOOKUP_SEP

# ---------------------------------------------------------------------
# Fetching Fields
# ---------------------------------------------------------------------

def queryset_fetch_fields(queryset: QuerySet, field_lookups: t.List[str]) -> QuerySet:
    """ Modifies the given queryset to fetch only the specified fields, including related fields.
    :param queryset: The initial queryset to modify.
    :param field_lookups: A list of field lookups to fetch, which can include related fields using Django's lookup syntax (e.g., 'roles__id').
    :return: A modified queryset that fetches only the specified fields.
    """
    # Need to sort otherwise the non related field will override the related field in the lookup_map
    # Ex: 'roles' must be processed before 'roles__id' otherwise 'roles' will override 'roles__id'
    # # in the lookup_map and we will lose the information that we need to fetch 'id' field of the related model 'roles'
    field_lookups.sort(reverse=False)

    field_splits = [f.split(LOOKUP_SEP) for f in field_lookups]
    lookup_map = {}
    for item in field_splits:
        deep_set(lookup_map, item, {})

    only_fields, prefetches = model_prepare_fetch_fields(queryset.model, lookup_map)
    if only_fields:
        queryset = queryset.only(*only_fields)
    else:
        pk_fname = queryset.model._meta.pk.name  # pylint: disable=protected-access
        queryset = queryset.only(pk_fname)

    for dummy, prefetch_obj in prefetches.items():
        queryset = queryset.prefetch_related(prefetch_obj)
    return queryset


def model_prepare_fetch_fields(model: Model, field_lookups: t.Dict[str, t.Dict[str, t.Any]]) -> t.Tuple[t.Set[str], t.Dict[str, t.Dict]]:
    only_fields = set()
    prefetch = {}
    for fname, fval in field_lookups.items():
        field = model._meta.get_field(fname)
        if field.is_relation:
            related_model = field.related_model

            prefetch_current_field = False
            # TODO: optimize with maybe check JOIN and select_related if so
            if field.one_to_one or field.many_to_one:
                # The column holding the foreign key is on this row, and both the
                # prefetch and a bare-pk serialization read it: deferred, it would
                # be loaded by one query per instance.
                if field.concrete:
                    only_fields.add(fname)
                if fval: # need fields of the ForeignKey
                    prefetch_current_field = True
            elif field.many_to_many or field.one_to_many:
                prefetch_current_field = True

            if prefetch_current_field:
                related_only_fields, related_prefetch = model_prepare_fetch_fields(related_model, fval)
                # The reverse side of a relation (`Project.account` of
                # `Account.project`): django matches each prefetched row to its
                # instance through the foreign key column of the related model,
                # which no sub-field names. Deferred, it would be loaded by one
                # query per related row.
                if related_only_fields and not field.concrete and (field.one_to_one or field.one_to_many):
                    related_only_fields.add(field.field.name)
                qs = related_model.objects.all()
                if related_only_fields:
                    qs = qs.only(*related_only_fields)
                # A relation of the related model is already a `Prefetch` on its own
                # lookup, relative to that model: nested as it is.
                for related_prefetch_obj in related_prefetch.values():
                    qs = qs.prefetch_related(related_prefetch_obj)
                prefetch[fname] = Prefetch(
                    fname,
                    queryset=qs,
                )
        else:
            only_fields.add(fname)
    return only_fields, prefetch


def model_instance_to_dict(instance, back_reference: t.Optional[str] = None) -> t.Dict[str, t.Any]:
    """ Converts a Django model instance to a dictionary with only the fetched fields, including prefetched related objects.
        For relations, the result dict will contain a list of related objects converted to dicts as well.
        :param back_reference: the cache name of the relation leading back to the
            instance this one was reached from, left out (see below).
    """
    values = {}
    for key, value in instance.__dict__.items():
        if key not in ["_state", "_prefetched_objects_cache"]:
            values[key] = value
    # Forward relations (foreign key, one-to-one) resolved by `Prefetch` or
    # `select_related` land in the field cache, and nowhere else: `__dict__` only
    # holds the raw `<fname>_id`, and the prefetch cache only holds the reverse and
    # many-to-many ones. Without this a nested foreign key silently vanishes from
    # every list payload, while retrieve/create/update -- which serialize the
    # instance itself rather than this dict -- keep it.
    #
    # Prefetching a one-to-one, or a reverse foreign key, also caches the parent
    # on each related object -- Django does it so that reading back costs no
    # query. That back reference is no fetched field, and following it would go
    # round forever: `payment.account_movement.payment.account_movement...`.
    for key, value in instance._state.fields_cache.items():
        if key != back_reference:
            values[key] = (
                model_instance_to_dict(value, _back_reference(instance, key)) if value is not None else None
            )
    for key, value in instance.__dict__.get("_prefetched_objects_cache", {}).items():
        values[key] = [model_instance_to_dict(i, _back_reference(instance, key)) for i in value]
    return values


def _back_reference(instance, cache_name) -> t.Optional[str]:
    """The cache name, on a related object, of the relation leading back to
    `instance` through its relation cached as `cache_name`."""
    for field in instance._meta.get_fields():
        # No `remote_field` on a generic foreign key: nothing leads back.
        if field.is_relation and field.remote_field is not None and _cache_name(field) == cache_name:
            return _cache_name(field.remote_field)
    return None


def _cache_name(field) -> t.Optional[str]:
    # A many-to-many field has no field cache: its prefetch is keyed by its name.
    return getattr(field, "cache_name", field.name)


# ---------------------------------------------------------------------
# Ordering Queryset
# ---------------------------------------------------------------------


def queryset_order_by_fields(
    queryset: QuerySet,
    ordering_fields: t.List[str],
    add_pk: bool = True,
    null_last_fields: t.Union[t.List[str], t.Literal["__all__"]] = None,
) -> QuerySet:
    """Modifies the given queryset to order by the specified fields, which can include related fields using Django's lookup syntax (e.g., 'roles__id').
    :param queryset: The initial queryset to modify.
    :param ordering_fields: A list of field lookups to order by, which can include related fields using Django's lookup syntax (e.g., 'roles__id').
    :param add_pk: Whether to ensure deterministic order by adding the primary key.
    :param null_last_fields: A list of fields or "__all__" to apply NULLS LAST ordering.
    :return: A modified queryset ordered by the specified fields.
    """
    # Ensure deterministic order by adding PK
    if add_pk:
        pk_field = queryset.model._meta.pk
        if (
            pk_field.name not in ordering_fields
            and f"-{pk_field.name}" not in ordering_fields
        ):
            ordering_fields.append(pk_field.name)

    # Null Last Fields (convert into F-expression)
    new_ordering_fields = []
    for order_field_expr in ordering_fields:
        if isinstance(order_field_expr, str):
            order_field_name = order_field_expr.replace("-", "")
            desc = "-" in order_field_expr

            order_params = {}
            if null_last_fields == "__all__" or order_field_name in null_last_fields:
                if queryset.model._meta.get_field(
                    order_field_name
                ).null:  # only nullable field
                    order_params["nulls_last"] = True

            order_field_expr = (
                F(order_field_name).desc(**order_params)
                if desc
                else F(order_field_name).asc(**order_params)
            )

        new_ordering_fields.append(order_field_expr)

    return queryset.order_by(*new_ordering_fields)
