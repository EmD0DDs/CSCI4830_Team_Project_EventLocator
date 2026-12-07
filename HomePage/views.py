import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta

from django.shortcuts import get_object_or_404, render, redirect
from django.contrib import messages
from django.contrib.staticfiles import finders
from django.utils.text import slugify
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.db.models import Q
from django.utils.dateparse import parse_date, parse_time
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .APIcalls import Events
from .forms import EventForm
from .models import Bookmark, Event

logger = logging.getLogger(__name__)

# Downtown Omaha, used when the browser doesn't send a location
OMAHA_LAT, OMAHA_LON = 41.2565, -95.9345
SEARCH_RADIUS_MILES = 25
CARDS_PER_GROUP = 3
CACHE_SECONDS = 15 * 60

# Home page category button -> PredictHQ categories.
# Each button gets its own API request, so busy categories (lots of "community" events)
# can't push the others off the page.
GROUP_CATEGORIES = {
    "Music": "concerts,performing-arts",
    "Sports": "sports",
    "Communication": "conferences,expos",
    "Education": "academic",
    "Others": "community,festivals",
}

# PredictHQ category -> home page category button
CATEGORY_GROUPS = {
    category: group
    for group, categories in GROUP_CATEGORIES.items()
    for category in categories.split(",")
}

# Card pictures and label style for each home page category (the API has no event photos).
# Cards in the same category take turns through their pictures.
CATEGORY_STYLE = {
    "Music": (["HomePage/images/concert(1).webp"], "music-label"),
    "Sports": (["HomePage/images/Baskeball.jpg", "HomePage/images/slides/slide10.jpg"], "sports-label"),
    "Communication": (["HomePage/images/slides/slide06.jpg", "HomePage/images/slides/slide03.jpg"], "other-label"),
    "Education": (["HomePage/images/slides/slide11.jpg", "HomePage/images/slides/slide08.jpg"], "other-label"),
    "Others": (["HomePage/images/omahaFarmersMarket.jpeg", "HomePage/images/slides/slide02.jpg", "HomePage/images/slides/slide03.jpg"], "other-label"),
}

# Kenneth's sample cards, shown when the API gives us nothing (no internet, trial ended, no events).
# (title, place, days from today, start time, category, picture, picture description)
# Dates move with today so the samples always look upcoming.
DEMO_EVENTS = [
    ("UNO Fall Concert", "Baxter Arena", 3, time(19, 0), "Music",
     "HomePage/images/concert(1).webp", "Concert crowd and illuminated stage"),
    ("UNO Mavericks Home Game", "Baxter Arena, Omaha, NE", 5, time(14, 0), "Sports",
     "HomePage/images/Baskeball.jpg", "Basketball players on an indoor court"),
    ("Omaha Farmers Market", "Old Market, Omaha, NE", 10, time(10, 0), "Others",
     "HomePage/images/omahaFarmersMarket.jpeg", "Shoppers walking through the Omaha Old Market farmers market"),
]


def demo_events():
    today = timezone.localdate()
    return [
        {
            "title": title,
            "place": place,
            "start": datetime.combine(today + timedelta(days=days), start_time),
            "show_time": True,
            "category": category,
            "image": image,
            "alt": alt,
            "label_class": CATEGORY_STYLE[category][1],
        }
        for title, place, days, start_time, category, image, alt in DEMO_EVENTS
    ]


def _coordinates(request):
    """Browser location from ?lat=&lon= (set by home_page.js), else Omaha."""
    try:
        lat = float(request.GET["lat"])
        lon = float(request.GET["lon"])
    except (KeyError, ValueError):
        return OMAHA_LAT, OMAHA_LON
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return OMAHA_LAT, OMAHA_LON
    return round(lat, 2), round(lon, 2)


def _to_card(event, index_in_group):
    group = CATEGORY_GROUPS.get(event.get("Category"), "Others")
    images, label_class = CATEGORY_STYLE[group]
    try:
        start = datetime.fromisoformat(event.get("Start_Time", ""))
    except ValueError:
        start = None
    address = event.get("Location") or ""
    if address == "Location unavailable":
        address = ""
    address = address.removesuffix(", United States of America")
    # PredictHQ's predicted attendance; APIcalls turns missing values into "None"/"Not Available"
    try:
        attendance = int(event.get("Attendance", ""))
    except ValueError:
        attendance = None
    return {
        "title": event.get("Title"),
        "description": event.get("Description") if event.get("Description") not in (None, "Not Available") else "",
        "place": event.get("Venue") or address or "N/A",
        "attendance": f"{attendance:,}" if attendance else None,
        "start": start,
        # All-day events start at midnight; show only the date for those
        "show_time": start is not None and (start.hour, start.minute) != (0, 0),
        "category": group,
        "image": images[index_in_group % len(images)],
        "label_class": label_class,
    }


def _group_events(group, lat, lon):
    """The soonest few events for one category button, or None if the request failed."""
    try:
        return Events().get_event(GROUP_CATEGORIES[group], SEARCH_RADIUS_MILES, "mi", "Omaha", 0,
                                  lat=lat, lon=lon, limit=CARDS_PER_GROUP)
    except Exception:
        logger.exception("Could not load %s events from PredictHQ", group)
        return None


def upcoming_events(lat, lon):
    """Upcoming events near (lat, lon) as card dicts, a few per category, soonest first.
    Cached; returns [] if the API fails."""
    cache_key = f"home-events:{lat}:{lon}"
    cards = cache.get(cache_key)
    if cards is not None:
        return cards
    # One request per category, sent at the same time so the page isn't slowed down
    with ThreadPoolExecutor(max_workers=len(GROUP_CATEGORIES)) as pool:
        results = list(pool.map(lambda group: _group_events(group, lat, lon), GROUP_CATEGORIES))
    if all(events is None for events in results):
        return []
    cards = []
    for events in results:
        for index, event in enumerate((events or [])[:CARDS_PER_GROUP]):
            cards.append(_to_card(event, index))
    # Cards without a date go last
    cards.sort(key=lambda card: (card["start"] is None, card["start"] or datetime.max))
    # Only cache complete results, so a failed category is retried on the next visit
    if None not in results:
        cache.set(cache_key, cards, CACHE_SECONDS)
    return cards

# Create your views here.
def _local_event_image(event, fallback):
    name = slugify(event.name)
    if name:
        for extension in ("jpg", "jpeg", "png", "webp"):
            path = f"HomePage/images/events/{name}.{extension}"
            if finders.find(path):
                return path
    return fallback


def _database_event_card(event, is_bookmarked=False):
    images, label_class = CATEGORY_STYLE.get(event.category, CATEGORY_STYLE["Others"])
    return {
        "event_id": event.pk,
        "title": event.name,
        "place": event.location,
        "description": event.description,
        "price": event.price,
        "age_req": event.age_req,
        "host_name": event.host.first_name or event.host.username,
        "start": datetime.combine(event.date, event.time),
        "show_time": True,
        "category": event.category,
        "image": _local_event_image(event, images[0]),
        "label_class": label_class,
        "is_bookmarked": is_bookmarked,
    }


@login_required(login_url='login_signup')
def home_page(request):
    lat, lon = _coordinates(request)
    api_events = upcoming_events(lat, lon)
    bookmarked_ids = set(request.user.bookmarks.values_list("event_id", flat=True))
    events = Event.objects.filter(
        visibility="public", date__gte=timezone.localdate()
    ).select_related("host").order_by("date", "time", "pk")
    saved_cards, community_cards = [], []
    for event in events:
        card = _database_event_card(event, event.pk in bookmarked_ids)
        (saved_cards if card["is_bookmarked"] else community_cards).append(card)
    def card_date(card):
        start = card.get("start")
        return (start is None, start.replace(tzinfo=None) if start else datetime.max)

    cards = sorted(saved_cards, key=card_date) + sorted(community_cards + api_events, key=card_date)
    is_demo = not cards
    if is_demo:
        cards = demo_events()
    cards = [dict(card) for card in cards[:6]]
    used_images = set()
    for card in cards:
        image = card.get("image")
        if image and image in used_images:
            alternatives = CATEGORY_STYLE.get(card["category"], CATEGORY_STYLE["Others"])[0]
            image = next((path for path in alternatives if path not in used_images), None)
            card["image"] = image
        if image:
            used_images.add(image)
    return render(request, "home.html", {"events": cards, "is_demo": is_demo})


@login_required(login_url='login_signup')
def host_event(request):
    if request.method == "POST":
        form = EventForm(request.POST)
        if form.is_valid():
            event = form.save(commit=False)
            event.host = request.user
            event.save()
            messages.success(request, "Event created!")
            return redirect("host_event")
    else:
        form = EventForm()
    return render(request, "host_event.html", {"form": form})


def _parse(parser, value):
    """Return a parsed date/time, or None if blank or invalid."""
    try:
        return parser(value) if value else None
    except ValueError:
        return None


def public_events(request):
    filters = {
        "q": request.GET.get("q", "").strip(),
        "category": request.GET.get("category", "").strip(),
        "location": request.GET.get("location", "").strip(),
        "date": request.GET.get("date", "").strip(),
        "time": request.GET.get("time", "").strip(),
        "max_price": request.GET.get("max_price", "").strip(),
    }

    events = Event.objects.filter(visibility="public").select_related("host").order_by("date", "time")

    if filters["q"]:
        events = events.filter(
            Q(name__icontains=filters["q"])
            | Q(description__icontains=filters["q"])
            | Q(location__icontains=filters["q"])
        )
    #Category
    valid_categories = [c[0] for c in Event.CATEGORY_CHOICES]
    if filters["category"] in valid_categories:
        events = events.filter(category=filters["category"])

    # Location
    if filters["location"]:
        events = events.filter(location__icontains=filters["location"])

    # Date
    date = _parse(parse_date, filters["date"])
    if date:
        events = events.filter(date__gte=date)


    # Time
    time = _parse(parse_time, filters["time"])
    if time:
        events = events.filter(time__lte=time)

    # Max price
    if filters["max_price"]:
        try:
            events = events.filter(price__lte=float(filters["max_price"]))
        except ValueError:
            pass

    bookmarked_ids = set()
    if request.user.is_authenticated:
        bookmarked_ids = set(request.user.bookmarks.values_list("event_id", flat=True))

    return render(request, "view_events.html", {
        "events": events,
        "filters": filters,
        "categories": Event.CATEGORY_CHOICES,
        "bookmarked_ids": bookmarked_ids,
    })


@require_POST
@login_required(login_url="login_signup")
def toggle_bookmark(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    if event.visibility != "public":
        raise Http404

    bookmark, created = Bookmark.objects.get_or_create(user=request.user, event=event)
    if created:
        messages.success(request, "Event bookmarked.")
    else:
        bookmark.delete()
        messages.success(request, "Bookmark removed.")

    next_url = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("view_events")


@login_required(login_url="login_signup")
def bookmarks_view(request):
    bookmarks = (
        Bookmark.objects.filter(user=request.user, event__visibility="public")
        .select_related("event", "event__host")
        .order_by("event__date", "event__time")
    )
    cards = [_database_event_card(bookmark.event, True) for bookmark in bookmarks]
    return render(request, "bookmarks.html", {"bookmarks": bookmarks, "events": cards})


@login_required(login_url="login_signup")
def edit_event(request, event_id):
    event = get_object_or_404(Event, pk=event_id, host=request.user)
    if request.method == "POST":
        form = EventForm(request.POST, instance=event)
        if form.is_valid():
            event = form.save(commit=False)
            event.validation = False
            event.save()
            messages.success(request, "Event updated. It will be reviewed again before it is verified.")
            return redirect("event_detail", event_id=event.pk)
    else:
        form = EventForm(instance=event)
    return render(request, "host_event.html", {
        "form": form,
        "editing": True,
        "event": event,
    })


@login_required(login_url="login_signup")
def delete_event(request, event_id):
    event = get_object_or_404(Event, pk=event_id, host=request.user)
    if request.method == "POST":
        event.delete()
        messages.success(request, "Event deleted.")
        return redirect("my_events")
    return render(request, "event_confirm_delete.html", {"event": event})


@login_required(login_url="login_signup")
def my_events(request):
    events = Event.objects.filter(host=request.user).order_by("date", "time")
    return render(request, "my_events.html", {"events": events})


def event_detail(request, event_id):
    event = get_object_or_404(Event, pk=event_id)
    is_host = request.user.is_authenticated and event.host_id == request.user.pk
    if event.visibility != "public" and not is_host:
        raise Http404
    is_bookmarked = request.user.is_authenticated and Bookmark.objects.filter(
        user=request.user, event=event
    ).exists()
    return render(request, "event_detail.html", {
        "event": event, "is_bookmarked": is_bookmarked, "is_host": is_host,
    })
