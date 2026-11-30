# Run: python -m unittest discover tests
import unittest

from tmobile_bill_agent.auth import (
    GUEST, MEMBER, allowed_emails, display_name, extractions_left, is_allowed, resolve_role)

ALLOWED = {"alice@example.com"}


def google_user(email="alice@example.com", **extra):
    return {"is_logged_in": True, "email": email, "email_verified": True, **extra}


class DisplayNameTest(unittest.TestCase):
    def test_prefers_full_name(self):
        self.assertEqual(display_name({"name": "Alice Smith", "given_name": "Alice",
                                       "email": "a@x.com"}), "Alice Smith")

    def test_falls_back_to_given_name_then_email(self):
        self.assertEqual(display_name({"name": " ", "given_name": "Alice"}), "Alice")
        self.assertEqual(display_name({"email": "a@x.com"}), "a@x.com")

    def test_no_user_is_guest(self):
        self.assertEqual(display_name(None), "Guest")
        self.assertEqual(display_name({}), "Guest")


class AllowlistTest(unittest.TestCase):
    def test_configured_list_wins_and_is_case_insensitive(self):
        allowed = allowed_emails([" Alice@Example.com "], ["bob@example.com"])
        self.assertEqual(allowed, {"alice@example.com"})
        self.assertTrue(is_allowed("ALICE@example.com", allowed))
        self.assertFalse(is_allowed("bob@example.com", allowed))

    def test_falls_back_to_billing_config_emails(self):
        self.assertEqual(allowed_emails([], ["Bob@example.com", ""]), {"bob@example.com"})
        self.assertEqual(allowed_emails(None, []), set())

    def test_empty_email_never_allowed(self):
        self.assertFalse(is_allowed("", {""}))
        self.assertFalse(is_allowed(None, ALLOWED))


class ResolveRoleTest(unittest.TestCase):
    def test_allowed_google_user_is_member(self):
        self.assertEqual(resolve_role(google_user(), ALLOWED, False), MEMBER)

    def test_other_google_user_is_guest(self):
        self.assertEqual(resolve_role(google_user("eve@example.com"), ALLOWED, False), GUEST)

    def test_unverified_email_is_guest(self):
        user = google_user(email_verified=False)
        self.assertEqual(resolve_role(user, ALLOWED, False), GUEST)

    def test_guest_button(self):
        self.assertEqual(resolve_role(None, ALLOWED, True), GUEST)

    def test_nobody_shows_login_page(self):
        self.assertIsNone(resolve_role(None, ALLOWED, False))
        self.assertIsNone(resolve_role({"is_logged_in": False}, ALLOWED, False))


class GuestLimitTest(unittest.TestCase):
    def test_runs_left(self):
        self.assertEqual(extractions_left(0, 3), 3)
        self.assertEqual(extractions_left(3, 3), 0)
        self.assertEqual(extractions_left(5, 3), 0)


if __name__ == "__main__":
    unittest.main()
