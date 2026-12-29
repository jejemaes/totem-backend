from unittest.mock import patch

from django.contrib.admin.sites import site
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase

from core.testing import create_with_parent_path
from website.models import Menu


class TestMenuModel(TestCase):
    """What the model holds on its own, around the service: the path is
    `MenuService`'s to write (see `ParentPathMixin`), and its tests are there.
    Here, the constraints and checks that do not depend on any writer."""

    @classmethod
    def setUpTestData(cls):
        cls.root = create_with_parent_path(Menu, name="Root")

    def test_a_plain_save_writes_no_path(self):
        # Nothing derives it on the model any more: a writer going around the
        # service gets no path. Hence the admin, which adds nothing.
        menu = Menu.objects.create(name="Elsewhere")

        self.assertEqual(menu.parent_path, "")

    def test_a_record_cannot_be_its_own_parent(self):
        with self.assertRaisesMessage(IntegrityError, "website_menu_parent_not_self"):
            with transaction.atomic():
                # A link, or `menu_page_or_link` fails first.
                Menu.objects.filter(pk=self.root.pk).update(parent=self.root.pk, link="/a/")

    def test_the_depth_is_bounded_by_a_constraint(self):
        # 9 levels of ULIDs and their separators: what was `MENU_MAX_DEPTH`
        # characters long before, and still is.
        nine = "".join(f"{self.root.pk}/" for _ in range(9))
        Menu.objects.filter(pk=self.root.pk).update(parent_path=nine)

        with self.assertRaisesMessage(IntegrityError, "website_menu_parent_path_depth"):
            with transaction.atomic():
                Menu.objects.filter(pk=self.root.pk).update(parent_path=f"{nine}{self.root.pk}/")

    def test_the_path_is_built_from_ulids(self):
        # One pk per level: the pk length is what sets the length of a level,
        # 26 characters plus a separator.
        child = create_with_parent_path(Menu, name="Child", parent=self.root, link="/a/")

        self.assertEqual(len(child.parent_path), 2 * 27)
        self.assertEqual(Menu.parent_path_step(), 27)
        self.assertEqual(Menu.parent_path_depth(child.parent_path), 2)


class TestMenuChecks(TestCase):
    """`ParentPathModelMixin.check`: the depth declared against the column and
    against the constraint, which are declared apart from it."""

    def test_no_error(self):
        self.assertEqual([error.id for error in Menu.check()], [])

    def test_deeper_than_the_column(self):
        # 270 characters hold 10 levels: 11 overflows the column, and no longer
        # matches the constraint, built for 9.
        with patch.object(Menu, "PARENT_PATH_MAX_DEPTH", 11):
            self.assertEqual([error.id for error in Menu.check()], ["parent_path.E002", "parent_path.E003"])

    def test_the_constraint_drifting_from_the_depth(self):
        with patch.object(Menu, "PARENT_PATH_MAX_DEPTH", 5):
            self.assertEqual([error.id for error in Menu.check()], ["parent_path.E003"])


class TestMenuAdmin(TestCase):
    """The admin writes through `Model.save()`, which writes no path: it edits no
    parent, and adds nothing."""

    def setUp(self):
        self.model_admin = site._registry[Menu]
        self.request = RequestFactory().get("/")

    def test_no_addition(self):
        self.assertFalse(self.model_admin.has_add_permission(self.request))

    def test_the_parent_is_read_only(self):
        self.assertIn("parent", self.model_admin.get_readonly_fields(self.request))
        self.assertIn("parent_path", self.model_admin.get_readonly_fields(self.request))


class TestMenuPrimaryKey(TestCase):

    def test_primary_key_is_a_ulid(self):
        menu = Menu.objects.create(name="Root")

        self.assertEqual(len(menu.pk), 26)
        self.assertTrue(menu.pk.isalnum())

    def test_primary_keys_sort_in_creation_order(self):
        first = Menu.objects.create(name="First")
        second = Menu.objects.create(name="Second")

        self.assertLess(first.pk, second.pk)
