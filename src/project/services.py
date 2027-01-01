from asgiref.sync import sync_to_async
from django.db.models import Case, F, Q, Value, When
from django.utils import timezone
from ninja import FilterSchema

from core.services import CreateMixin, ReadMixin, ServiceBase, UpdateMixin
from core.services.exceptions import ServiceValidationError, ServiceValidationMultiError
from account.services import AccountService, BudgetService
from document.services import DocumentFolderService
from project.choices import PROJECT_STATUS_TRANSITIONS, ProjectStatus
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
    """A project and what it generates: a folder for its documents, an account,
    and the budget of that account -- which needs the account, so is generated
    with it only.

    `create` makes a bare project, for the other services, the admin and the
    tests; the API exposes `generate` only, which also makes what the options of
    the project ask for, in the same transaction. The options are chosen once:
    nothing is generated, linked or unlinked afterwards.

    What a project generated follows it: a new name or code, a new responsible
    for the budget, and the archiving, are carried to it in the transaction of
    the write (`_update_postprocess`).
    Its service locks those fields, so the project is their only writer.

    No `DeleteMixin`: a project is archived, never deleted (`toggle_archive`).
    Nor is `active` in the update schema: the archiving is an operation of its
    own, over a selection of projects.

    A project is created `created`. Its status moves forward only, or from
    finished back to created (`PROJECT_STATUS_TRANSITIONS`), and stamps the
    dates no client writes: moving to running stamps `date_start`, to finished
    `date_end`, and back to created clears both (`_update`).
    """

    async def _default_values(self, fields=None):
        """A project whose user is not given is the acting user's: see
        `BudgetService._default_values`."""
        values = await super()._default_values(fields)
        if self.user is not None and (fields is None or "user" in fields):
            values["user"] = self.user.pk
        return values

    def validate_data(self, data, instance):
        # Staying in a status is no move: a client sending back the record it
        # read, unchanged, is not refused.
        if "status" in data and instance is not None:
            current, status = instance.status, data["status"]
            if status != current and status not in PROJECT_STATUS_TRANSITIONS[current]:
                raise self.ValidationError(
                    f"A project cannot go from {current} to {status}.", key="status"
                )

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
        # Here rather than on the schema: a caller building the schema in python
        # meets the same rule. Keyed as `to_internal_values` keys a creation.
        if data.option_budget and not data.option_account:
            raise ServiceValidationMultiError(
                {0: ServiceValidationError("A budget is generated along with an account only.", key="option_budget")},
                code="invalid_data",
            )
        service = self.with_context(
            **{GENERATE_OPTIONS: {
                "document": data.option_document, "account": data.option_account, "budget": data.option_budget,
            }}
        )
        [project] = await service.create([data])
        return project

    def _create_postprocess(self, instances):
        options = self.context.get(GENERATE_OPTIONS) or {}
        if options.get("document"):
            self.env.get(DocumentFolderService)._create_for_projects(instances)
        if options.get("account"):
            accounts = self.env.get(AccountService)._create_for_projects(instances)
            if options.get("budget"):
                self.env.get(BudgetService)._create_for_projects(instances, accounts)
        return instances

    # Update

    def _update(self, scoped_queryset, filters, internal_values):
        """The update, plus the dates a change of status stamps.

        Written in the same UPDATE, as expressions of the row rather than
        values: an update writes the same values on every record it selects,
        while a record already in the status keeps its date -- in SQL, `status`
        is read before the write. Here rather than in a postprocess, which would
        no longer know which records moved.
        """
        if "status" in internal_values:
            internal_values = {**internal_values, **self._status_dates(internal_values["status"])}
        return super()._update(scoped_queryset, filters, internal_values)

    @staticmethod
    def _status_dates(status):
        """The values of the dates written along with a move to `status`."""
        if status == ProjectStatus.CREATED:
            # Only ever reached from finished, or from created itself: both dates go.
            return {"date_start": None, "date_end": None}
        field = "date_start" if status == ProjectStatus.RUNNING else "date_end"
        return {field: Case(When(~Q(status=status), then=Value(timezone.now())), default=F(field))}

    def _update_postprocess(self, queryset, update_values):
        pks = list(queryset.values_list("pk", flat=True))
        self.env.get(AccountService)._sync_from_projects(pks, update_values)
        self.env.get(BudgetService)._sync_from_projects(pks, update_values)
        self.env.get(DocumentFolderService)._sync_from_projects(pks, update_values)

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
