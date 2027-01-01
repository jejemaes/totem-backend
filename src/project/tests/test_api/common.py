from datetime import datetime, timezone

from account.models import Account
from project.choices import ProjectStatus
from project.models import Project
from user.tests.test_api.common import CommonTestMixin as UserCommonTestMixin

PROJECT_ID1 = "01JR0000000000000000000001"
PROJECT_ID2 = "01JR0000000000000000000002"
PROJECT_ID3 = "01JR0000000000000000000003"

ACCOUNT_RING_ID = "01JA0000000000000000000011"
ACCOUNT_MORIA_ID = "01JA0000000000000000000013"
ACCOUNT_SHIRE_ID = "01JA0000000000000000000021"

PROJECT_SCOPES = ["totem.project.create", "totem.project.read", "totem.project.update"]

PERMISSION_DENIED = {"detail": ["You do not have permission to perform this action."]}


class CommonTestMixin(UserCommonTestMixin):
    """ The projects every API test of `project` reads. Data only.

    On top of the users, `role` and API key of `user`:

        RING    Quest of the Ring   Frodon   running, since 2026-09-23             account RING
        GONDOR  Siege of Gondor     Gollum   created                                no account
        MORIA   Moria Expedition    nobody   finished, 2026-01-10 .. 2026-02-20     account MORIA
                                             and archived                           inactive

    Plus SHIRE "Bag End", an account of no project: what a project cannot be
    named or coded after, and what the lock leaves alone.

    `role` is granted nothing here: each test class grants its scopes.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.project_ring, cls.project_gondor, cls.project_moria = Project.objects.bulk_create([
            Project(
                id=PROJECT_ID1, code="RING", name="Quest of the Ring", user=cls.user_frodon,
                status=ProjectStatus.RUNNING, date_start=datetime(2026, 9, 23, 8, 0, tzinfo=timezone.utc),
                note="<p>One ring to rule them all</p>",
            ),
            Project(id=PROJECT_ID2, code="GONDOR", name="Siege of Gondor", user=cls.user_gollum),
            Project(
                id=PROJECT_ID3, code="MORIA", name="Moria Expedition", active=False, status=ProjectStatus.FINISHED,
                date_start=datetime(2026, 1, 10, 8, 0, tzinfo=timezone.utc),
                date_end=datetime(2026, 2, 20, 17, 30, tzinfo=timezone.utc),
            ),
        ])
        cls.account_ring, cls.account_moria, cls.account_shire = Account.objects.bulk_create([
            Account(id=ACCOUNT_RING_ID, code="RING", name="Quest of the Ring", project=cls.project_ring),
            Account(
                id=ACCOUNT_MORIA_ID, code="MORIA", name="Moria Expedition", active=False, project=cls.project_moria
            ),
            Account(id=ACCOUNT_SHIRE_ID, code="SHIRE", name="Bag End"),
        ])
        Account.objects.refresh_computed()
