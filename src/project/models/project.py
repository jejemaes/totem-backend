from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Count, F, Q
from django.utils import timezone

from core.orm.fields import ComputedField, ComputedQuerySetMixin, HtmlField, ULIDField
from project.choices import ProjectStatus

# The code of a project becomes the code of its account: the same format, so
# generating the account never fails on a code the project accepted.
from account.models import Account, Budget, Expense
from account.models.account import ACCOUNT_CODE_PATTERN, amount_field


class ProjectQuerySet(ComputedQuerySetMixin, models.QuerySet):

    def update(self, **kwargs):
        # See `AccountQuerySet.update`.
        kwargs.setdefault("update_date", timezone.now())
        return super().update(**kwargs)


class Project(models.Model):
    """A shell gathering what an undertaking needs, each chosen once, when the
    project is generated (`ProjectService.generate`): for now an account,
    tracking its revenues and expenses.

    What is generated is linked from its own side (`Account.project`), and
    follows the project: its name, its code and its archiving are the project's,
    written through the project only. A project is never deleted, only archived.
    """

    id = ULIDField("ID", primary_key=True)
    # Unique, as the name of an account is: the name is copied to the account,
    # and a duplicate is better refused on the project than on its account.
    name = models.CharField("Name", max_length=255)
    code = models.CharField(
        "Code",
        max_length=50,
        validators=[RegexValidator(ACCOUNT_CODE_PATTERN)],
        help_text="Upper case letters, digits, '_' and '-' only. Also the code of the account of the project.",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Responsible",
        related_name="projects",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        help_text="The user in charge of the project.",
    )
    contact = models.ForeignKey(
        "contact.Contact",
        verbose_name="Contact",
        related_name="projects",
        null=True,
        blank=True,
        # A project outlives its contact: it only loses who it was for.
        on_delete=models.SET_NULL,
        help_text="The person or company the project is for.",
    )
    status = models.CharField(
        "Status",
        max_length=16,
        choices=ProjectStatus.choices,
        default=ProjectStatus.CREATED,
        help_text="Moves forward only, or from finished back to created; stamps the dates.",
    )
    # Stamped by `ProjectService` when the status moves, and written by no
    # client: when the project started running, and when it finished.
    date_start = models.DateTimeField(
        "Start Date", null=True, blank=True, help_text="When the project started running."
    )
    date_end = models.DateTimeField("End Date", null=True, blank=True, help_text="When the project finished.")
    note = HtmlField("Note", null=True, blank=True)
    active = models.BooleanField(
        "Active",
        default=True,
        help_text="Archived when inactive, along with what the project generated.",
    )

    # Virtual, read from what the project generated: each is a column of one row
    # there (`Budget.total_planned_amount`, `Account.balance`), already kept in
    # sync by its own writes. Storing it here would copy it, and recompute every
    # project on each movement of its account. Null when the project generated
    # none: no budget is not a budget planning nothing.
    total_planned_amount = ComputedField(
        "Total Planned Amount",
        output_field=amount_field(),
        prefetch_method="prefetch_total_planned_amount",
        help_text="What the budget of the project plans; null without a budget.",
    )
    total_practical_amount = ComputedField(
        "Total Practical Amount",
        output_field=amount_field(),
        prefetch_method="prefetch_total_practical_amount",
        help_text="The balance of the account of the project; null without an account.",
    )
    # Virtual, as the totals: storing it would recompute the project on each
    # expense written on its account. Zero rather than null without an account:
    # a count of nothing is zero.
    expense_count = ComputedField(
        "Expense Count",
        output_field=models.IntegerField(),
        prefetch_method="prefetch_expense_count",
        help_text="The expenses booked on the account of the project.",
    )

    create_date = models.DateTimeField("Create Date", auto_now_add=True)
    update_date = models.DateTimeField("Update Date", auto_now=True)

    objects = ProjectQuerySet.as_manager()

    class Meta:
        verbose_name = "Project"
        verbose_name_plural = "Projects"
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                name="unique_project_name",
                violation_error_message="A project with that name already exists.",
            ),
            models.UniqueConstraint(
                fields=["code"],
                name="unique_project_code",
                violation_error_message="A project with that code already exists.",
            ),
            models.CheckConstraint(
                condition=Q(code__regex=ACCOUNT_CODE_PATTERN),
                name="project_code_format",
                violation_error_message="The code may only contain upper case letters, digits, '_' and '-'.",
            ),
            models.CheckConstraint(
                condition=Q(date_start__isnull=True) | Q(date_end__isnull=True) | Q(date_end__gte=F("date_start")),
                name="project_dates_order",
                violation_error_message="The end date cannot be before the start date.",
            ),
        ]

    def __str__(self):
        return f"[{self.code}] {self.name}"

    # Computed fields

    @classmethod
    def prefetch_total_planned_amount(cls, instances):
        # One query whatever the number of projects; a project with no budget
        # is missing, which reads as None.
        return dict(
            Budget.objects.filter(project__in=[i.pk for i in instances])
            .values_list("project_id", "total_planned_amount")
        )

    @classmethod
    def prefetch_total_practical_amount(cls, instances):
        return dict(
            Account.objects.filter(project__in=[i.pk for i in instances]).values_list("project_id", "balance")
        )

    @classmethod
    def prefetch_expense_count(cls, instances):
        # One grouped read; every project given, so none reads as None.
        pks = [i.pk for i in instances]
        counts = dict(
            Expense.objects.filter(account__project__in=pks)
            .order_by()
            .values("account__project")
            .annotate(n=Count("pk"))
            .values_list("account__project", "n")
        )
        return {pk: counts.get(pk, 0) for pk in pks}
