from asgiref.sync import sync_to_async
from ninja import FilterSchema

from core.services import CreateMixin, ReadMixin, ServiceBase, UpdateMixin
from core.services.exceptions import ServiceValidationError, ServiceValidationMultiError
from account.services import AccountService
from project.models import Project
from project.schemas import ProjectCreateSchema, ProjectGenerateSchema, ProjectUpdateSchema

# The context key telling `_create_postprocess` what `generate` asked for.
GENERATE_OPTIONS = "project_generate_options"


class ProjectService(
    CreateMixin[ProjectCreateSchema],
    ReadMixin,
    UpdateMixin[ProjectUpdateSchema],
    ServiceBase[Project],
):
    """A project and what it generates: for now its account.

    `create` makes a bare project, for the other services, the admin and the
    tests; the API exposes `generate` only, which also makes what the options of
    the project ask for, in the same transaction. The options are chosen once:
    nothing is generated, linked or unlinked afterwards.

    What a project generated follows it: a new name or code, and the archiving,
    are carried to it in the transaction of the write (`_update_postprocess`).
    Its service locks those fields, so the project is their only writer.

    No `DeleteMixin`: a project is archived, never deleted (`toggle_archive`).
    Nor is `active` in the update schema: the archiving is an operation of its
    own, over a selection of projects.
    """

    async def _default_values(self, fields=None):
        """A project whose user is not given is the acting user's: see
        `BudgetService._default_values`."""
        values = await super()._default_values(fields)
        if self.user is not None and (fields is None or "user" in fields):
            values["user"] = self.user.pk
        return values

    def validate_data(self, data, instance):
        # Also the `project_dates_order` constraint, which names no field. Checked
        # when either date changes, the other one read from the record.
        if "date_start" in data or "date_end" in data:
            def value(name):
                if name in data:
                    return data[name]
                return getattr(instance, name) if instance is not None else None

            date_start, date_end = value("date_start"), value("date_end")
            if date_start is not None and date_end is not None and date_end < date_start:
                raise self.ValidationError("The end date cannot be before the start date.", key="date_end")

    # Generate

    async def generate(self, data: ProjectGenerateSchema) -> Project:
        """Create a project, and what its options ask for.

        Through `create`, so the defaults, the validation and the access rules of
        a creation all apply: a `ProjectGenerateSchema` is a `ProjectCreateSchema`,
        whose fields `create` reads only. The options reach `_create_postprocess`
        through the context, inside the creation's transaction.
        """
        if not isinstance(data, ProjectGenerateSchema):
            raise TypeError(
                f"{type(self).__name__}.generate expects a ProjectGenerateSchema instance, "
                f"got {type(data).__name__}."
            )
        service = self.with_context(**{GENERATE_OPTIONS: {"account": data.option_account}})
        [project] = await service.create([data])
        return project

    def _create_postprocess(self, instances):
        options = self.context.get(GENERATE_OPTIONS) or {}
        if options.get("account"):
            self.env.get(AccountService)._create_for_projects(instances)
        return instances

    # Update

    def _update_postprocess(self, queryset, update_values):
        self.env.get(AccountService)._sync_from_projects(
            list(queryset.values_list("pk", flat=True)), update_values
        )

    # Archive

    async def toggle_archive(self, filters, is_active: bool) -> int:
        """Archive (`is_active` false) or restore the projects `filters` selects,
        along with what they generated. Returns the count written.

        Through the update of the service, so the update access rules and
        `_update_postprocess` apply, in one transaction; but not through `update`
        itself, whose schema leaves `active` out on purpose. Refused if the
        selection is empty, which would be every project: see
        `DocumentService.move`.
        """
        expression = filters.get_filter_expression() if isinstance(filters, FilterSchema) else filters
        if not expression:
            raise ServiceValidationMultiError(
                {"filters": ServiceValidationError("Select the projects with at least one filter.", key="filters")},
                code="invalid_filters",
            )
        scoped_queryset = await self.apply_access_rules(self.get_queryset(), "update")
        count, _queryset = await sync_to_async(self._update, thread_sensitive=True)(
            scoped_queryset, filters, {"active": bool(is_active)}
        )
        return count
