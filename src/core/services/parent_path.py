"""The materialized path of a tree: the service side, where every write of it is.

See `core.orm.parent_path` for the model side and the shape of the path.
"""

from django.core import exceptions
from django.core.exceptions import EmptyResultSet, ImproperlyConfigured
from django.db import connection
from django.db.models import Max
from django.db.models.functions import Length

from core.orm.parent_path import PARENT_PATH_SEPARATOR, ParentPathModelMixin
from core.utils.tree import HierarchyTree


class ParentPathMixin:
    """Keeps `parent_path` up to date, guards the shape of the tree, reads it.

    Placed before `CreateMixin` and `UpdateMixin` in the bases of the service,
    whose hooks it extends:

    - a creation derives the path from the parent, in
      `_create_preprocess_values`;
    - `validate_data` refuses a cycle and a tree deeper than
      `PARENT_PATH_MAX_DEPTH`;
    - a move recomputes the paths of the subtrees moved, and of nothing else, in
      `_update_postprocess`.

    Here and not on the QuerySet, unlike the other derived values of this
    codebase: the depth and the cycle are refused with an error on `parent`,
    which only the service can give, and the path is written next to them. The
    price is that a write going around the service leaves the path stale, so the
    admin of such a model keeps `parent` read-only and adds nothing.
    """

    # The order of siblings in `read_tree`: `HierarchyTree` appends the children
    # in the order of the queryset.
    tree_ordering = ["name"]

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        model = getattr(cls, "model", None)
        if model is not None and not issubclass(model, ParentPathModelMixin):
            raise ImproperlyConfigured(
                f"{cls.__name__} keeps a materialized path, so {model.__name__} must "
                "inherit ParentPathModelMixin."
            )

    # ------------------------------------------
    # Create
    # ------------------------------------------

    def _create_preprocess_values(self, internal_data):
        """The path of each record, from its parent: no query, the parent was
        resolved to an instance by `to_internal_values`.

        The pk is set here, on the values, rather than left to the model default
        when the instance is built: the path ends with it. A parent is always an
        existing record, never one of the same batch, since it is resolved
        through `browse` before anything is created.
        """
        pk_name = self.model._meta.pk.attname
        for values in internal_data:
            if values.get(pk_name) is None:
                values[pk_name] = self.model._meta.pk.get_default()
            parent = values.get("parent")
            values["parent_path"] = f"{parent.parent_path if parent else ''}{values[pk_name]}{PARENT_PATH_SEPARATOR}"
        return super()._create_preprocess_values(internal_data)

    # ------------------------------------------
    # Validate
    # ------------------------------------------

    def validate_data(self, data, instance):
        super().validate_data(data, instance)
        if "parent" not in data:
            return
        parent = data["parent"]
        max_depth = self.model.PARENT_PATH_MAX_DEPTH
        parent_depth = self.model.parent_path_depth(parent.parent_path if parent else None)
        # "This menu item...", "This document folder...": the article of a
        # demonstrative fits any model name.
        name = str(self.model._meta.verbose_name).lower()
        too_deep = f"A tree of {str(self.model._meta.verbose_name_plural).lower()} is at most {max_depth} levels deep"

        if instance is None:
            if parent_depth + 1 > max_depth:
                raise self.ValidationError(f"{too_deep}.", key="parent")
            return

        if parent is None:
            # A root: its subtree only goes up, and was within the depth already.
            return

        if parent.pk == instance.pk:
            raise self.ValidationError(f"This {name} cannot be its own parent.", key="parent")

        # `parent.parent_path` is the current path of the proposed parent, and it
        # holds `instance.pk` exactly when that parent sits below the instance.
        # The recompute walks down from the moved records, so a cycle would not
        # fail there: the records of the cycle would keep their paths, true to
        # no tree. No query: the parent was resolved to an instance.
        if str(instance.pk) in parent.parent_path.split(PARENT_PATH_SEPARATOR):
            raise self.ValidationError(
                f"This {name} cannot be moved under one of its own descendants.", key="parent"
            )

        # The subtree moves by `parent_depth + 1 - depth`: only a move down can
        # take it past the depth, and only then is its height read -- one query,
        # the longest path below the instance.
        depth = self.model.parent_path_depth(instance.parent_path)
        shift = parent_depth + 1 - depth
        if shift <= 0:
            return
        # Unscoped on purpose: a descendant the acting user may not read is
        # moved all the same, and counts for the depth all the same.
        longest = self.model.objects.filter(
            parent_path__startswith=instance.parent_path
        ).aggregate(longest=Max(Length("parent_path")))["longest"]
        deepest = (longest or 0) // self.model.parent_path_step()
        if deepest + shift > max_depth:
            raise self.ValidationError(
                f"{too_deep}: moved there, this {name} and its descendants would "
                f"reach {deepest + shift}.",
                key="parent",
            )

    # ------------------------------------------
    # Update
    # ------------------------------------------

    def _update_postprocess(self, queryset, update_values):
        super()._update_postprocess(queryset, update_values)
        # `parent_id` for a caller writing the column directly: `to_internal_values`
        # puts the resolved instance under `parent`.
        if "parent" in update_values or "parent_id" in update_values:
            self._recompute_parent_path(queryset)

    def _recompute_parent_path(self, queryset):
        """Recompute the paths of the records of `queryset` and of everything
        below them, in one statement.

        Walks down from the moved records, not from the roots: a move rewrites
        its subtree and nothing else. Their parent was not moved -- a record
        moved under one it moves too is a cycle, refused by `validate_data` -- so
        its stored path is current. A record moved along with one of its
        descendants is no longer that descendant's parent: the walk does not
        reach the descendant twice.

        `queryset` is given as a subquery, not as pks: what `_update_atomic`
        hands to its postprocess is a queryset, and reading its pks would cost a
        query.
        """
        table = connection.ops.quote_name(self.model._meta.db_table)
        pk = connection.ops.quote_name(self.model._meta.pk.column)
        parent = connection.ops.quote_name(self.model._meta.get_field("parent").column)
        try:
            moved, params = queryset.values("pk").query.sql_with_params()
        except EmptyResultSet:
            # Raised by the compiler on a filter matching nothing: nothing moved.
            return
        # `concat` skips a NULL: the path of a root is its own pk.
        query = f"""
            WITH RECURSIVE tree (id, parent_path) AS (
                SELECT row.{pk}, concat(parent.parent_path, row.{pk}, %s)
                FROM {table} row LEFT JOIN {table} parent ON parent.{pk} = row.{parent}
                WHERE row.{pk} IN ({moved})
            UNION ALL
                SELECT row.{pk}, concat(tree.parent_path, row.{pk}, %s)
                FROM {table} row JOIN tree ON row.{parent} = tree.id
            )
            UPDATE {table} row SET parent_path = tree.parent_path
            FROM tree WHERE row.{pk} = tree.id
        """
        with connection.cursor() as cursor:
            cursor.execute(query, [PARENT_PATH_SEPARATOR, *params, PARENT_PATH_SEPARATOR])

    # ------------------------------------------
    # Read
    # ------------------------------------------

    async def read_tree(self, root_pk):
        """The subtree rooted at `root_pk`, as a `TreeNode`; None for no
        `root_pk`, or one that does not exist or may not be read.

        Two queries at any depth: the root's own path, then the subtree. Not one
        with the path as a subquery: postgres only serves a `LIKE` from the
        prefix index when its pattern is a constant, known when the query is
        planned.

        Its children come in `tree_ordering`. A record hidden by an access rule
        leaves its children under an empty node (`data` None).
        """
        if root_pk is None:
            # A caller passes whatever menu a website points at, possibly none.
            return None
        root_queryset = await self.browse([root_pk])
        try:
            # `only`: the path is all this first query is for, the rows
            # themselves come back with the subtree.
            root = await root_queryset.only("parent_path").afirst()
        except (TypeError, ValueError, exceptions.ValidationError):
            # An ill-typed pk is "no such record", not a crash: the caller may be
            # a widget marker carrying whatever string an author typed.
            return None
        if root is None:
            return None

        queryset = self._read_tree_queryset(await self.read(
            filters={"parent_path__startswith": root.parent_path},
            ordering=self.tree_ordering,
        ))
        tree = HierarchyTree()
        # One materialization hop, then a purely synchronous tree build.
        async for record in queryset:
            # The root's own parent sits *outside* the subtree, so it is
            # inserted as a root itself: `HierarchyTree.insert` would otherwise
            # stand in an empty node for that parent, and the empty node -- not
            # the root -- is what has no parent.
            parent_pk = None if record.pk == root.pk else record.parent_id
            tree.insert(record.pk, parent_pk, record)

        # Looked up by pk rather than through `get_roots()`: an access rule
        # hiding an intermediate record leaves an empty node behind, which is a
        # root too. `.get` and not `[]`: the queryset comes back empty when the
        # root exists but the read of the tree is denied.
        return tree.node_map.get(root.pk)

    async def read_forest(self):
        """Every tree, as the list of their roots (`TreeNode`), in
        `tree_ordering`. One query.

        The roots are the records without a parent: an empty node left by a
        record an access rule hides is not one.
        """
        queryset = self._read_tree_queryset(await self.read(ordering=self.tree_ordering))
        tree = HierarchyTree()
        # Collected in the order of the queryset, not read from `get_roots()`: a
        # child read before its parent puts an empty node in the map first, so
        # the order of the map is not the order asked.
        root_pks = []
        async for record in queryset:
            tree.insert(record.pk, record.parent_id, record)
            if record.parent_id is None:
                root_pks.append(record.pk)
        return [tree.node_map[pk] for pk in root_pks]

    def _read_tree_queryset(self, queryset):
        """The queryset of a tree read, to narrow or to complete: a relation the
        caller reads once the tree is built must be loaded here, since it is no
        longer in a `sync_to_async` hop then."""
        return queryset
