from datetime import date

from account.models import Account
from project.models import Project
from user.tests.test_services.common_user import UserServiceCommonMixin

PROJECT_RING_ID = "01JR0000000000000000000001"
PROJECT_GONDOR_ID = "01JR0000000000000000000002"
PROJECT_MORIA_ID = "01JR0000000000000000000003"
PROJECT_UNKNOWN_ID = "01JR0000000000000000000099"

ACCOUNT_RING_ID = "01JA0000000000000000000011"
ACCOUNT_MORIA_ID = "01JA0000000000000000000013"
ACCOUNT_SHIRE_ID = "01JA0000000000000000000021"


class ProjectServiceCommonMixin(UserServiceCommonMixin):
    """ Three projects, two of them with the account they generated:

        RING    Quest of the Ring   Frodon   2026-09-23 .. 2027-03-25   account RING
        GONDOR  Siege of Gondor     Gollum   no dates                    no account
        MORIA   Moria Expedition    nobody   archived                    account MORIA, inactive

    Plus SHIRE "Bag End", an account of no project. Data only.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.project_ring, cls.project_gondor, cls.project_moria = Project.objects.bulk_create([
            Project(
                id=PROJECT_RING_ID, code="RING", name="Quest of the Ring", user=cls.user_frodon,
                date_start=date(2026, 9, 23), date_end=date(2027, 3, 25),
            ),
            Project(id=PROJECT_GONDOR_ID, code="GONDOR", name="Siege of Gondor", user=cls.user_gollum),
            Project(id=PROJECT_MORIA_ID, code="MORIA", name="Moria Expedition", active=False),
        ])
        Account.objects.bulk_create([
            Account(id=ACCOUNT_RING_ID, code="RING", name="Quest of the Ring", project=cls.project_ring),
            Account(
                id=ACCOUNT_MORIA_ID, code="MORIA", name="Moria Expedition", active=False, project=cls.project_moria
            ),
            Account(id=ACCOUNT_SHIRE_ID, code="SHIRE", name="Bag End"),
        ])
        Account.objects.refresh_computed()
