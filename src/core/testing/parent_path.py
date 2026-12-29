from core.orm.parent_path import PARENT_PATH_SEPARATOR


def with_parent_paths(*instances):
    """`instances`, unsaved, with the `parent_path` `ParentPathMixin` would give
    them on a creation: for test data written through the ORM, around the service.

    Parents before their children: the path of a child is built from the one of
    its parent, which must already be set. No query when the parent is given as
    an instance.
    """
    for instance in instances:
        parent = instance.parent
        instance.parent_path = f"{parent.parent_path if parent else ''}{instance.pk}{PARENT_PATH_SEPARATOR}"
    return list(instances)


def create_with_parent_path(model, **values):
    """`model.objects.create(**values)`, with the path a service creation would
    give the record."""
    instance, = with_parent_paths(model(**values))
    instance.save()
    return instance
