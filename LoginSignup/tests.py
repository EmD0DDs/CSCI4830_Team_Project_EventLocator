from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class ProfilePageTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="profile_user",
            email="profile@example.com",
            password="pass12345!",
            first_name="Profile",
            last_name="User",
        )
        self.other_user = user_model.objects.create_user(
            username="other_user",
            email="other@example.com",
            password="pass12345!",
        )

    def test_anonymous_get_redirects_to_login(self):
        response = self.client.get(reverse("profile"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login_signup"), response.url)

    def test_logged_in_get_prefills_profile_form(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.user.username)
        self.assertContains(response, self.user.email)

    def test_logged_in_post_saves_first_name(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            {
                "first_name": "Updated",
                "last_name": self.user.last_name,
                "username": self.user.username,
                "email": self.user.email,
            },
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Updated")

    def test_logged_in_post_rejects_another_users_email(self):
        self.client.force_login(self.user)
        original_email = self.user.email

        response = self.client.post(
            reverse("profile"),
            {
                "first_name": "Updated",
                "last_name": self.user.last_name,
                "username": self.user.username,
                "email": self.other_user.email,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, original_email)
        self.assertTrue(response.context["form"].errors)
        self.assertContains(response, "already exists")
