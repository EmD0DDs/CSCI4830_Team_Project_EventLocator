from datetime import date, time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from HomePage.models import Bookmark, Event


class EventListingUITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="event_listing_ui",
            email="event_ui@example.com",
            password="testpass123!",
        )
        self.event = Event.objects.create(
            name="Community Art Walk",
            host=self.user,
            date=date(2027, 1, 15),
            time=time(18, 30),
            location="Omaha Arts Center",
            age_req=0,
            description="Art, music, and local vendors",
            price=0,
            category="Music",
            visibility="public",
        )

    def test_public_page_has_separate_styles_and_labeled_filters(self):
        response = self.client.get(reverse("view_events"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HomePage/css/view_events.css")
        self.assertContains(response, 'for="filter-search"')
        self.assertContains(response, 'for="filter-category"')
        self.assertContains(response, 'for="filter-location"')
        self.assertContains(response, 'for="filter-date"')
        self.assertContains(response, 'for="filter-time"')
        self.assertContains(response, 'for="filter-price"')
        self.assertContains(response, "Community Art Walk")
        self.assertContains(response, "1 event")
        self.assertNotContains(response, "HomePage/css/home.css")

    def test_search_filters_still_work_and_keep_values(self):
        response = self.client.get(reverse("view_events"), {
            "q": "Art Walk",
            "category": "Music",
            "location": "Omaha",
            "date": "2027-01-01",
            "time": "19:00",
            "max_price": "10",
        })
        self.assertContains(response, "Community Art Walk")
        self.assertContains(response, 'value="Art Walk"')
        self.assertContains(response, '<option value="Music" selected>Music</option>', html=True)
        self.assertContains(response, 'value="2027-01-01"')

    def test_no_results_shows_clear_filter_action(self):
        response = self.client.get(reverse("view_events"), {"q": "No matching event"})
        self.assertContains(response, "No events found")
        self.assertContains(response, "Clear filters")
        self.assertNotContains(response, "Community Art Walk")

    def test_bookmark_form_preserves_existing_behavior(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("view_events"))
        self.assertContains(response, "☆ Bookmark")
        self.assertContains(response, 'aria-label="Bookmark Community Art Walk"')

        Bookmark.objects.create(user=self.user, event=self.event)
        response = self.client.get(reverse("view_events"))
        self.assertContains(response, "★ Bookmarked")
        self.assertContains(response, 'aria-label="Remove bookmark for Community Art Walk"')

    def test_bookmark_post_toggles_for_signed_in_user(self):
        self.client.force_login(self.user)
        toggle_url = reverse("toggle_bookmark", args=[self.event.pk])
        listing_url = reverse("view_events")

        response = self.client.post(toggle_url, {"next": listing_url})
        self.assertRedirects(response, listing_url)
        self.assertTrue(Bookmark.objects.filter(user=self.user, event=self.event).exists())
        self.assertContains(self.client.get(listing_url), "★ Bookmarked")

        response = self.client.post(toggle_url, {"next": listing_url})
        self.assertRedirects(response, listing_url)
        self.assertFalse(Bookmark.objects.filter(user=self.user, event=self.event).exists())
        self.assertContains(self.client.get(listing_url), "☆ Bookmark")

    def test_guest_does_not_see_bookmark_action(self):
        response = self.client.get(reverse("view_events"))
        self.assertContains(response, "Community Art Walk")
        self.assertNotContains(response, "☆ Bookmark")
        self.assertNotContains(response, "★ Bookmarked")


class HomeBookmarkIntegrationTests(TestCase):
    def setUp(self):
        from django.utils import timezone
        from datetime import timedelta
        users = get_user_model()
        self.user = users.objects.create_user(username="home_owner", email="home_owner@example.com")
        self.other = users.objects.create_user(username="home_other", email="home_other@example.com")
        self.client.force_login(self.user)
        self.date = timezone.localdate() + timedelta(days=3)

    def create_event(self, name, **kwargs):
        fields = dict(name=name, host=self.other, date=self.date, time=time(18),
                      location="Omaha", description="Community event", price=0,
                      age_req=0, category="Music", visibility="public")
        fields.update(kwargs)
        return Event.objects.create(**fields)

    def test_hosted_event_appears_in_listing_and_home(self):
        from unittest.mock import patch
        response = self.client.post(reverse("host_event"), {
            "name": "Hosted concert", "description": "Music", "date": self.date.isoformat(),
            "time": "18:00", "location": "Omaha", "age_req": "0", "price": "0",
            "category": "Music", "visibility": "public",
        })
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(reverse("view_events")), "Hosted concert")
        with patch("HomePage.views.upcoming_events", return_value=[]):
            response = self.client.get(reverse("home"))
        self.assertContains(response, "Hosted concert")
        self.assertContains(response, 'aria-label="Bookmark Hosted concert"')
        self.assertNotContains(response, "these are sample events")

    def test_home_bookmarks_are_saved_and_prioritized_per_user(self):
        from unittest.mock import patch
        first = self.create_event("Earlier event", time=time(10))
        saved = self.create_event("Later event", time=time(20))
        self.create_event("Private event", visibility="private")
        url = reverse("toggle_bookmark", args=[saved.pk])
        self.client.post(url, {"next": reverse("home")})
        self.assertTrue(Bookmark.objects.filter(user=self.user, event=saved).exists())
        self.assertContains(self.client.get(reverse("bookmarks")), "Later event")
        with patch("HomePage.views.upcoming_events", return_value=[]):
            response = self.client.get(reverse("home"))
            self.assertContains(response, 'aria-label="Remove bookmark for Later event"')
            self.assertNotContains(response, "Private event")
            self.assertEqual([card["event_id"] for card in response.context["events"]], [saved.pk, first.pk])
            self.client.force_login(self.other)
            response = self.client.get(reverse("home"))
            self.assertEqual([card["event_id"] for card in response.context["events"]], [first.pk, saved.pk])
            self.assertContains(response, 'aria-label="Bookmark Later event"')
            self.client.force_login(self.user)
            self.client.post(url, {"next": reverse("home")})
            self.assertFalse(Bookmark.objects.filter(user=self.user, event=saved).exists())

    def test_sample_cards_have_no_fake_bookmark(self):
        from unittest.mock import patch
        with patch("HomePage.views.upcoming_events", return_value=[]):
            response = self.client.get(reverse("home"))
        self.assertContains(response, "these are sample events")
        self.assertNotContains(response, 'class="home-bookmark-form"')

    def test_account_pages_use_top_navigation_and_username_fallback(self):
        for route in ("profile", "bookmarks"):
            response = self.client.get(reverse(route))
            self.assertContains(response, "Hello, home_owner")
            self.assertNotContains(response, 'class="account-nav"')
            self.assertContains(response, "My Profile")
            self.assertContains(response, "My Bookmarks")

class EventDetailsIntegrationTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        self.user = get_user_model().objects.create_user(username="details_user", email="details@example.com")
        self.other = get_user_model().objects.create_user(username="details_other", email="details_other@example.com")
        self.client.force_login(self.user)
        self.event = Event.objects.create(name="Live test event", host=self.other,
            date=timezone.localdate() + timedelta(days=2), time=time(18), location="Local venue",
            description="Full event description", category="Music", visibility="public", price=0, age_req=0)

    def test_home_listing_detail_and_bookmark(self):
        from unittest.mock import patch
        url = reverse("event_detail", args=[self.event.pk])
        with patch("HomePage.views.upcoming_events", return_value=[]):
            self.assertContains(self.client.get(reverse("home")), f'href="{url}"')
        self.assertContains(self.client.get(reverse("view_events")), f'href="{url}"')
        self.assertContains(self.client.get(url), "Full event description")
        self.assertRedirects(self.client.post(reverse("toggle_bookmark", args=[self.event.pk]), {"next": url}), url)
        self.assertContains(self.client.get(url), "★ Bookmarked")
        self.assertContains(self.client.get(reverse("bookmarks")), f'href="{url}"')
        with patch("HomePage.views.upcoming_events", return_value=[]):
            self.assertContains(self.client.get(reverse("home")), 'aria-label="Remove bookmark for Live test event"')
        self.client.force_login(self.other)
        self.assertContains(self.client.get(url), "☆ Bookmark")
        self.assertNotContains(self.client.get(reverse("bookmarks")), "Live test event")

    def test_private_details_are_not_public(self):
        self.event.visibility = "private"
        self.event.save()
        self.assertEqual(self.client.get(reverse("event_detail", args=[self.event.pk])).status_code, 404)

    def test_no_duplicate_account_navigation(self):
        for route in ("profile", "bookmarks"):
            response = self.client.get(reverse(route))
            self.assertContains(response, "Hello, details_user")
            self.assertNotContains(response, 'class="account-nav"')
            self.assertNotContains(response, 'class="account-nav-link"')
            self.assertContains(response, "My Profile")
            self.assertContains(response, "My Bookmarks")

    def test_empty_database_has_filters_and_create_action(self):
        self.event.delete()
        response = self.client.get(reverse("view_events"))
        self.assertContains(response, 'id="filter-search"')
        self.assertContains(response, 'id="filter-category"')
        self.assertContains(response, "Filter events")
        self.assertContains(response, "Host an event")


class EventDetailsPopupTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        self.user = get_user_model().objects.create_user(username="popup_user", email="popup@example.com")
        self.client.force_login(self.user)
        day = timezone.localdate() + timedelta(days=3)
        self.music = Event.objects.create(name="Concert test", host=self.user, date=day,
            time=time(19), location="Baxter Arena", description="Full concert information",
            price=25, age_req=18, category="Music", visibility="public")
        self.sports = Event.objects.create(name="Sports test", host=self.user, date=day,
            time=time(12), location="Lincoln", description="Game information", price=0,
            age_req=0, category="Sports", visibility="public")

    def test_filters_exclude_nonmatching_events_and_clear_restores_list(self):
        url = reverse("view_events")
        cases = ({"q": "Concert test"}, {"category": "Music"}, {"location": "Baxter"},
                 {"time": "13:00"}, {"max_price": "0"}, {"date": "2099-01-01"})
        for i, filters in enumerate(cases):
            with self.subTest(filters=filters):
                response = self.client.get(url, filters)
                expected = [self.music.pk] if i < 3 else [self.sports.pk] if i < 5 else []
                self.assertEqual([e.pk for e in response.context["events"]], expected)
        self.assertEqual(len(self.client.get(url).context["events"]), 2)

    def test_listing_and_home_have_full_details_dialog(self):
        from unittest.mock import patch
        with patch("HomePage.views.upcoming_events", return_value=[]):
            for route in ("home", "view_events"):
                response = self.client.get(reverse(route))
                for item in ('class="event-details-dialog"', 'Full concert information',
                             'Baxter Arena', '18+', '$25.00', 'Minimum age', 'View details'):
                    self.assertContains(response, item)
                self.assertNotContains(response, 'class="external-event-details"')

    def test_bookmark_is_saved_and_prioritized(self):
        from unittest.mock import patch
        self.client.post(reverse("toggle_bookmark", args=[self.music.pk]), {"next": reverse("view_events")})
        with patch("HomePage.views.upcoming_events", return_value=[]):
            response = self.client.get(reverse("home"))
        self.assertEqual(response.context["events"][0]["event_id"], self.music.pk)
        self.assertTrue(response.context["events"][0]["is_bookmarked"])
        self.assertContains(self.client.get(reverse("bookmarks")), "Concert test")


class UpcomingPreviewTests(TestCase):
    def test_home_shows_six_and_listing_keeps_all(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        user = get_user_model().objects.create_user(username="upcoming_user", email="upcoming@example.com")
        self.client.force_login(user)
        events = []
        for day in range(1, 9):
            events.append(Event.objects.create(name=f"Upcoming {day}", host=user,
                date=timezone.localdate() + timedelta(days=day), time=time(18), location="Omaha",
                description="Event", category="Music", visibility="public", price=0, age_req=0))
        with patch("HomePage.views.upcoming_events", return_value=[]):
            response = self.client.get(reverse("home"))
            self.assertEqual([card["event_id"] for card in response.context["events"]],
                             [event.pk for event in events[:6]])
            self.assertContains(response, "View all events")
            images = [card["image"] for card in response.context["events"] if card.get("image")]
            self.assertEqual(len(images), len(set(images)))
            Bookmark.objects.create(user=user, event=events[-1])
            response = self.client.get(reverse("home"))
            self.assertEqual([card["event_id"] for card in response.context["events"]],
                             [events[-1].pk] + [event.pk for event in events[:5]])
        self.assertEqual(len(self.client.get(reverse("view_events")).context["events"]), 8)

    def test_event_image_matches_name(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from HomePage.views import _local_event_image
        event = SimpleNamespace(name="Jazz Night")
        with patch("HomePage.views.finders.find", side_effect=lambda path: path if path.endswith("jazz-night.webp") else None):
            self.assertEqual(_local_event_image(event, "fallback.jpg"), "HomePage/images/events/jazz-night.webp")
        with patch("HomePage.views.finders.find", return_value=None):
            self.assertEqual(_local_event_image(event, "fallback.jpg"), "fallback.jpg")

class SavedEventCardTests(TestCase):
    def test_bookmarks_reuse_home_card_and_details(self):
        from datetime import timedelta
        from django.utils import timezone
        user = get_user_model().objects.create_user(username="saved_card", email="saved_card@example.com")
        self.client.force_login(user)
        event = Event.objects.create(name="Saved concert", host=user, date=timezone.localdate()+timedelta(days=1),
            time=time(18), location="Baxter Arena", description="Concert information", category="Music",
            visibility="public", price=25, age_req=18)
        Bookmark.objects.create(user=user, event=event)
        response = self.client.get(reverse("bookmarks"))
        self.assertTemplateUsed(response, "home-event-card.html")
        self.assertContains(response, "Remove from bookmarks")
        self.assertContains(response, "Concert information")
        self.assertContains(response, "$25.00")
        self.assertContains(response, 'data-event-dialog="saved-details-1"')
        self.assertRedirects(self.client.post(reverse("toggle_bookmark", args=[event.pk]), {"next": reverse("bookmarks")}), reverse("bookmarks"))
        self.assertContains(self.client.get(reverse("bookmarks")), "You have no bookmarks yet.")
