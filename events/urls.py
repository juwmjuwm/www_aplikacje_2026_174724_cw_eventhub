from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import cbv_views, views
from .viewsets import CategoryViewSet, EventReviewViewSet, EventViewSet, TagViewSet, TicketViewSet

app_name = 'events'

router = DefaultRouter()
router.register(r'categories', CategoryViewSet, basename='categoqqry')
router.register(r'tags', TagViewSet, basename='tag')
router.register(r'events', EventViewSet, basename='event')
router.register(r'tickets', TicketViewSet, basename='ticket')
router.register(r'reviews', EventReviewViewSet, basename='review')

urlpatterns = [
    # Widoki HTML (MVT)
    path('', views.event_list, name='event-list'),
    path('event/<slug:slug>/', views.event_detail, name='event-detail'),
    path('category/<slug:category_slug>/', views.events_by_category, name='events-by-category'),
    path('about/', views.about_view, name='events-about'),

    # Endpointy widoków generycznych CBV (porównawczo)
    path('api/cbv/events/', cbv_views.EventListCreateGenericView.as_view(), name='generic-event-list'),
    path('api/cbv/events/<int:pk>/', cbv_views.EventRetrieveUpdateDestroyGenericView.as_view(), name='generic-event-detail'),

    # Endpointy użytkownika i uwierzytelniania
    path('api/register/', cbv_views.UserRegisterView.as_view(), name='api-register'),
    path('api/me/', cbv_views.CurrentUserProfileView.as_view(), name='api-current-user'),
    path('api/change-password/', cbv_views.ChangePasswordView.as_view(), name='api-change-password'),

    # Endpointy REST API v1 (ViewSets + Router + APIView)
    path('api/v1/summary/', cbv_views.PlatformSummaryAPIView.as_view(), name='api-platform-summary'),
    path('api/v1/', include(router.urls)),
]
