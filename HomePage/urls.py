from django.urls import path
from . import views


urlpatterns = [
    path('events/<int:event_id>/', views.event_detail, name='event_detail'),
    path('host-event/', views.host_event, name='host_event'),
    path('', views.home_page, name='home'),
    path('view-events/', views.public_events, name='view_events'),
    path('bookmark/<int:event_id>/', views.toggle_bookmark, name='toggle_bookmark'),
    path('bookmarks/', views.bookmarks_view, name='bookmarks'),
]