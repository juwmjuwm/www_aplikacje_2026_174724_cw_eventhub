from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response

from .models import Category, Event, Tag, Ticket
from .serializers import (
    CategorySerializer,
    EventListSerializer,
    EventModelSerializer,
    TagSerializer,
    TicketSerializer,
)


class CategoryViewSet(viewsets.ModelViewSet):
    """
    Kompletny zestaw operacji CRUD dla kategorii wydarzeń.
    """

    queryset = Category.objects.all()
    serializer_class = CategorySerializer

    def destroy(self, request, *args, **kwargs):
        """Blokada usunięcia kategorii, która posiada przypisane wydarzenia."""
        category = self.get_object()
        if category.events.exists():
            return Response(
                {"error": "Nie można usunąć kategorii, do której są przypisane wydarzenia."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)

    # GET /events/api/v1/categories/{id}/events/
    @action(detail=True, methods=['get'])
    def events(self, request, pk=None):
        """Zwraca opublikowane wydarzenia przypisane do danej kategorii."""
        category = self.get_object()
        events = (
            category.events.filter(is_published=True)
            .select_related('category', 'organizer')
            .prefetch_related('tags')
        )
        serializer = EventListSerializer(events, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class TagViewSet(viewsets.ModelViewSet):
    """
    Kompletny zestaw operacji CRUD dla tagów wydarzeń.
    """

    queryset = Tag.objects.all()
    serializer_class = TagSerializer

    # GET /events/api/v1/tags/{id}/events/
    @action(detail=True, methods=['get'])
    def events(self, request, pk=None):
        """Zwraca wszystkie opublikowane wydarzenia posiadające dany tag."""
        tag = self.get_object()
        events = (
            tag.events.filter(is_published=True)
            .select_related('category', 'organizer')
            .prefetch_related('tags')
        )
        serializer = EventListSerializer(events, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class EventViewSet(viewsets.ModelViewSet):
    """
    Kompletny zestaw operacji CRUD dla wydarzeń z dynamicznym wyborem serializatora
    oraz niestandardowymi akcjami biznesowymi.
    """

    queryset = Event.objects.select_related('category', 'organizer').prefetch_related('tags').all()
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_serializer_class(self):
        """
        Dla listy wydarzeń oraz akcji zwracających kolekcje używamy lżejszego EventListSerializer.
        Dla szczegółów (retrieve), własnych wydarzeń organizatora (my_organized) oraz zapisu używamy EventModelSerializer.
        """
        if self.action in ['list', 'upcoming', 'free_events']:
            return EventListSerializer
        return EventModelSerializer

    def perform_create(self, serializer):
        """Automatyczne powiązanie tworzonego wydarzenia z zalogowanym użytkownikiem."""
        serializer.save(organizer=self.request.user)

    # GET /events/api/v1/events/my_organized/
    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
    def my_organized(self, request):
        """Zwraca wszystkie wydarzenia organizowane przez bieżącego użytkownika (w tym szkice)."""
        events = (
            self.get_queryset()
            .filter(organizer=request.user)
            .order_by('-date')
        )
        is_published_param = request.query_params.get('is_published')
        if is_published_param is not None:
            param_lower = is_published_param.strip().lower()
            if param_lower in ('true', '1'):
                events = events.filter(is_published=True)
            elif param_lower in ('false', '0'):
                events = events.filter(is_published=False)

        serializer = self.get_serializer(events, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    # GET /events/api/v1/events/upcoming/
    @action(detail=False, methods=['get'])
    def upcoming(self, request):
        """Zwraca wyłącznie opublikowane wydarzenia, które odbędą się w przyszłości."""
        upcoming_events = (
            self.get_queryset()
            .filter(is_published=True, date__gte=timezone.now())
            .order_by('date')
        )
        serializer = self.get_serializer(upcoming_events, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    # GET /events/api/v1/events/free_events/
    @action(detail=False, methods=['get'])
    def free_events(self, request):
        """Zwraca opublikowane, bezpłatne wydarzenia (price=0)."""
        events = self.get_queryset().filter(is_published=True, price=0)
        serializer = self.get_serializer(events, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    # POST /events/api/v1/events/{id}/publish_toggle/
    @action(detail=True, methods=['post'])
    def publish_toggle(self, request, pk=None):
        """Przełącza status publikacji wydarzenia (is_published)."""
        event = self.get_object()
        event.is_published = not event.is_published
        event.save(update_fields=['is_published', 'updated_at'])
        status_text = "opublikowane" if event.is_published else "ukryte"
        return Response(
            {
                "message": f"Wydarzenie '{event.title}' zostało {status_text}.",
                "is_published": event.is_published,
            },
            status=status.HTTP_200_OK,
        )

    # POST / DELETE /events/api/v1/events/{id}/manage-tags/
    @action(detail=True, methods=['post', 'delete'], url_path='manage-tags')
    def manage_tags(self, request, pk=None):
        """Dynamicznie dopina lub odpina pojedynczy tag od wydarzenia."""
        event = self.get_object()
        tag_id = request.data.get('tag_id')
        if tag_id is None:
            return Response(
                {"error": "Pole 'tag_id' jest wymagane."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tag = get_object_or_404(Tag, pk=tag_id)

        if request.method == 'POST':
            event.tags.add(tag)
        elif request.method == 'DELETE':
            event.tags.remove(tag)

        serializer = TagSerializer(event.tags.all(), many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    # POST /events/api/v1/events/{id}/duplicate/
    @action(detail=True, methods=['post'])
    def duplicate(self, request, pk=None):
        """Tworzy kopię wskazanego wydarzenia jako szkic na kolejny tydzień."""
        original = self.get_object()
        new_slug = f"{original.slug[:200]}-kopia-{int(timezone.now().timestamp())}"

        new_event = Event.objects.create(
            title=f"{original.title} (Kopia)",
            slug=new_slug,
            category=original.category,
            organizer=request.user,
            description=original.description,
            location=original.location,
            date=original.date + timedelta(days=7),
            capacity=original.capacity,
            price=original.price,
            is_published=False,
        )
        new_event.tags.set(original.tags.all())

        serializer = EventModelSerializer(new_event)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class TicketViewSet(viewsets.ModelViewSet):
    """
    Endpoint biletów bieżącego użytkownika.
    """

    serializer_class = TicketSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Ticket.objects.filter(
            user=self.request.user
        ).select_related('event', 'user')

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
