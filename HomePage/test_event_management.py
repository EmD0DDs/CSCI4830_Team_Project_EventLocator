from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from HomePage.models import Bookmark, Event


class EventManagementTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.host = user_model.objects.create_user(
            username="event_host",
            email="event_host@example.com",
            password="pass12345!",
        )
        self.other = user_model.objects.create_user(
            username="event_other",
            email="event_other@example.com",
            password="pass12345!",
        )
        self.event_date = timezone.localdate() + timedelta(days=30)
        self.public_event = self.create_event("Public event")
        self.private_event = self.create_event("Private event", visibility="private")

    def create_event(self, name, **kwargs):
        fields = {
            "name": name,
            "host": self.host,
            "date": self.event_date,
            "time": time(18, 30),
            "location": "Omaha, NE",
            "age_req": 0,
            "description": "A test event",
            "price": 0,
            "category": "Music",
            "visibility": "public",
        }
        fields.update(kwargs)
        return Event.objects.create(**fields)

    def valid_event_data(self, **overrides):
        data = {
            "name": "Updated event",
            "description": "Updated description",
            "date": (timezone.localdate() + timedelta(days=45)).isoformat(),
            "time": "19:00",
            "location": "Updated venue",
            "price": "12.50",
            "age_req": "13",
            "category": "Sports",
            "visibility": "private",
        }
        data.update(overrides)
        return data

    def test_detail_visibility_and_host_actions(self):
        self.client.force_login(self.host)
        host_response = self.client.get(reverse("event_detail", args=[self.private_event.pk]))
        self.assertEqual(host_response.status_code, 200)
        self.assertContains(host_response, "Edit event")
        self.assertNotContains(host_response, "☆ Bookmark")
        self.assertContains(host_response, "Visibility: Private")

        self.client.force_login(self.other)
        self.assertEqual(
            self.client.get(reverse("event_detail", args=[self.private_event.pk])).status_code,
            404,
        )
        public_response = self.client.get(reverse("event_detail", args=[self.public_event.pk]))
        self.assertEqual(public_response.status_code, 200)
        self.assertNotContains(public_response, "Edit event")

        self.client.logout()
        self.assertEqual(
            self.client.get(reverse("event_detail", args=[self.public_event.pk])).status_code,
            200,
        )

    def test_edit_permissions_prevent_non_host_access(self):
        edit_url = reverse("edit_event", args=[self.public_event.pk])
        self.client.logout()
        response = self.client.get(edit_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login_signup"), response.url)

        self.client.force_login(self.other)
        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.post(edit_url, self.valid_event_data()).status_code, 404)
        self.public_event.refresh_from_db()
        self.assertEqual(self.public_event.name, "Public event")
        self.assertEqual(self.public_event.host, self.host)

    def test_edit_get_prefills_values_and_selected_category(self):
        self.client.force_login(self.host)
        response = self.client.get(reverse("edit_event", args=[self.public_event.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Public event"')
        self.assertContains(response, '<option value="Music" selected>Music</option>')

    def test_valid_edit_updates_event_and_requires_reverification(self):
        self.client.force_login(self.host)
        self.public_event.validation = True
        self.public_event.save()
        response = self.client.post(
            reverse("edit_event", args=[self.public_event.pk]),
            self.valid_event_data(),
        )
        self.assertRedirects(response, reverse("event_detail", args=[self.public_event.pk]))
        self.public_event.refresh_from_db()
        self.assertEqual(self.public_event.name, "Updated event")
        self.assertEqual(self.public_event.price, 12.5)
        self.assertEqual(self.public_event.category, "Sports")
        self.assertEqual(self.public_event.visibility, "private")
        self.assertEqual(self.public_event.host, self.host)
        self.assertFalse(self.public_event.validation)

    def test_invalid_edit_renders_error_without_changing_event(self):
        self.client.force_login(self.host)
        old_name = self.public_event.name
        response = self.client.post(
            reverse("edit_event", args=[self.public_event.pk]),
            self.valid_event_data(date=(timezone.localdate() - timedelta(days=1)).isoformat()),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "date", "The event date can't be in the past.")
        self.public_event.refresh_from_db()
        self.assertEqual(self.public_event.name, old_name)

    def test_delete_is_host_only_and_requires_post(self):
        url = reverse("delete_event", args=[self.public_event.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertTrue(Event.objects.filter(pk=self.public_event.pk).exists())

        self.client.force_login(self.host)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Event.objects.filter(pk=self.public_event.pk).exists())
        bookmark = Bookmark.objects.create(user=self.other, event=self.public_event)
        response = self.client.post(url)
        self.assertRedirects(response, reverse("my_events"))
        self.assertFalse(Event.objects.filter(pk=self.public_event.pk).exists())
        self.assertFalse(Bookmark.objects.filter(pk=bookmark.pk).exists())

    def test_my_events_is_user_scoped_includes_private_and_has_empty_state(self):
        self.client.force_login(self.host)
        response = self.client.get(reverse("my_events"))
        self.assertContains(response, "Public event")
        self.assertContains(response, "Private event")
        self.assertContains(response, "Private")

        self.client.force_login(self.other)
        response = self.client.get(reverse("my_events"))
        self.assertNotContains(response, "Public event")
        self.assertNotContains(response, "Private event")
        self.assertContains(response, "You haven't hosted any events yet.")

        self.client.logout()
        response = self.client.get(reverse("my_events"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login_signup"), response.url)

    def test_host_event_create_flow_is_unchanged(self):
        self.client.force_login(self.host)
        response = self.client.get(reverse("host_event"))
        self.assertContains(response, "Create Event")

        response = self.client.post(reverse("host_event"), self.valid_event_data())
        self.assertRedirects(response, reverse("host_event"))
        created = Event.objects.get(name="Updated event")
        self.assertEqual(created.host, self.host)
