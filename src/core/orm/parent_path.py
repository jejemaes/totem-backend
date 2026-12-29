"""The materialized path of a tree: the model side.

A model of a tree stores, on every record, the pks from the root down to the
record itself, each followed by `/`: `<root>/<child>/<record>/`. A subtree is
then a `parent_path__startswith` on its root's path, served by the prefix index,
and the ancestors of a record are read off its own path without a query.

This side only declares: the column, the depth, the constraints. Every write of
the path is `core.services.ParentPathMixin`'s, so a writer going around the
service -- the admin, a script -- leaves it stale. The admin of such a model
must keep `parent` read-only and refuse additions.
"""

from django.core import checks
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual

PARENT_PATH_SEPARATOR = "/"
# Ten levels of ULIDs: 26 characters and a separator each.
PARENT_PATH_MAX_LENGTH = 27 * 10


def parent_path_constraints(max_depth, step=27):
    """The constraints of a model of a tree, for its `Meta.constraints`.

    A function, not the `Meta` of the mixin: the constraints of an abstract
    `Meta` are built once, with the depth of the mixin, not of each model.
    `max_depth` must be the `PARENT_PATH_MAX_DEPTH` of the model, which
    `ParentPathModelMixin.check` verifies. `step` is the length of one level,
    the pk and its separator: 27 for a ULID.

    The depth is a constraint as well as a service check: the service refuses
    with an error on `parent`, before anything is written, and the constraint
    holds for what goes around the service, the recompute of the paths included.
    """
    return [
        models.CheckConstraint(
            condition=~Q(parent=F("pk")),
            name="%(app_label)s_%(class)s_parent_not_self",
            violation_error_message="A record cannot be its own parent.",
        ),
        models.CheckConstraint(
            condition=LessThanOrEqual(Length("parent_path"), max_depth * step),
            name="%(app_label)s_%(class)s_parent_path_depth",
            violation_error_message=f"A tree is at most {max_depth} levels deep.",
        ),
    ]


class ParentPathModelMixin(models.Model):
    """A record of a tree, with its materialized path.

    The concrete model declares `parent` itself -- a foreign key to itself,
    named `parent` -- since its `on_delete` and `related_name` are its own, and
    adds `parent_path_constraints(PARENT_PATH_MAX_DEPTH)` to its constraints.
    """

    # The number of levels, the root's included. Bounded by the length of the
    # column: see `check`.
    PARENT_PATH_MAX_DEPTH = 5

    # Indexed: every read of a subtree is a `parent_path__startswith`, and on
    # postgres `db_index` on a CharField also creates the `varchar_pattern_ops`
    # index that actually serves a prefix search.
    parent_path = models.CharField(
        "Parent Path",
        max_length=PARENT_PATH_MAX_LENGTH,
        editable=False,
        db_index=True,
        help_text="The pks from the root down to the record, each followed by '/'.",
    )

    class Meta:
        abstract = True

    @classmethod
    def parent_path_step(cls):
        """The length of one level of the path: the pk and its separator."""
        return cls._meta.pk.max_length + len(PARENT_PATH_SEPARATOR)

    @classmethod
    def parent_path_depth(cls, parent_path):
        """The depth of the record of `parent_path`, 1 for a root; 0 for no path,
        the depth of the parent of a root."""
        return (parent_path or "").count(PARENT_PATH_SEPARATOR)

    @classmethod
    def check(cls, **kwargs):
        """The depth against what the column can hold, and against the
        constraint: both are declared apart from `PARENT_PATH_MAX_DEPTH`, and
        drifting from it would only show past the depth the column allows, as a
        database error naming no field.

        A check rather than an assertion at import: run by every management
        command, the test runner included, and reported with the others.
        """
        errors = super().check(**kwargs)
        if cls._meta.abstract:
            return errors

        try:
            parent = cls._meta.get_field("parent")
        except FieldDoesNotExist:
            parent = None
        if parent is None or not parent.many_to_one or parent.related_model is not cls:
            errors.append(checks.Error(
                f"{cls.__name__} has a materialized path, so it must declare `parent`, "
                "a foreign key to itself.",
                obj=cls, id="parent_path.E001",
            ))

        step = cls.parent_path_step()
        max_length = cls._meta.get_field("parent_path").max_length
        if cls.PARENT_PATH_MAX_DEPTH * step > max_length:
            errors.append(checks.Error(
                f"{cls.__name__}.PARENT_PATH_MAX_DEPTH is {cls.PARENT_PATH_MAX_DEPTH}, but "
                f"`parent_path` holds {max_length // step} levels of {step} characters.",
                obj=cls, id="parent_path.E002",
            ))

        expected = parent_path_constraints(cls.PARENT_PATH_MAX_DEPTH, step)[1].condition
        name = f"{cls._meta.app_label}_{cls._meta.model_name}_parent_path_depth"
        declared = {constraint.name: constraint for constraint in cls._meta.constraints}
        if name not in declared or declared[name].condition != expected:
            errors.append(checks.Error(
                f"{cls.__name__} must declare `parent_path_constraints({cls.PARENT_PATH_MAX_DEPTH})` "
                "in its `Meta.constraints`, the depth being its `PARENT_PATH_MAX_DEPTH`.",
                obj=cls, id="parent_path.E003",
            ))
        return errors
