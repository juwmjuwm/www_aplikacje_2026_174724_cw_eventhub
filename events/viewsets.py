from datetime import timedelta

from django.db import transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import filters, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .filters import EventFilter
from .models import Category, Event, EventReview, Tag, Ticket
from .pagination import StandardResultsSetPagination
from .permissions import (
    HasConfirmedTicketForEvent,
    IsAdminOrReadOnly,
    IsOrganizerOrReadOnly,
    IsReviewAuthorOrReadOnly,
    IsTicketOwnerOrEventOrganizer,
)
from .serializers import (
    CategorySerializer,
    EventListSerializer,
    EventModelSerializer,
    EventReviewSerializer,
    RescheduleEventSerializer,
    TagSerializer,
    TicketSerializer,
)


class CategoryViewSet(viewsets.ModelViewSet):
    """
    Kompletny zestaw operacji CRUD dla kategorii wydarzeń.
    """

    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [IsAdminOrReadOnly]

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
    permission_classes = [IsAdminOrReadOnly]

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

    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_class = EventFilter
    search_fields = ['title', 'description', 'location', 'tags__name']
    ordering_fields = ['date', 'price', 'created_at', 'capacity']
    ordering = ['date']

    def get_queryset(self):
        """
        Dynamiczne zawężanie widoczności wydarzeń w zależności od roli użytkownika.
        """
        base_qs = (
            Event.objects.select_related('category', 'organizer')
            .prefetch_related('tags')
            .distinct()
        )
        user = self.request.user

        if user.is_authenticated and user.is_staff:
            return base_qs.all()
        if user.is_authenticated:
            return base_qs.filter(Q(is_published=True) | Q(organizer=user))
        return base_qs.filter(is_published=True)

    def get_permissions(self):
        """
        Dynamiczny dobór klas uprawnień na podstawie wykonywanej akcji (self.action).
        """
        if self.action in ['list', 'retrieve', 'upcoming', 'free_events']:
            permission_classes = [permissions.AllowAny]
        elif self.action in ['create', 'my_organized', 'book']:
            permission_classes = [permissions.IsAuthenticated]
        else:
            # update, partial_update, destroy, publish_toggle, duplicate, manage_tags, stats, reschedule
            permission_classes = [permissions.IsAuthenticated, IsOrganizerOrReadOnly]
        return [permission() for permission in permission_classes]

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
    @action(detail=False, methods=['get'])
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

    # POST /events/api/v1/events/{id}/book/
    @extend_schema(
        summary="Rezerwacja biletu na wydarzenie",
        description=(
            "Transakcyjna rezerwacja biletu zabezpieczona przed wyścigiem danych (overbooking) "
            "poprzez transaction.atomic() oraz select_for_update()."
        ),
        request=None,
        responses={
            201: OpenApiResponse(
                response=TicketSerializer,
                description="Bilet został pomyślnie zarezerwowany.",
            ),
            400: OpenApiResponse(
                description="Wydarzenie nieopublikowane lub użytkownik posiada już aktywny bilet.",
            ),
            401: OpenApiResponse(description="Brak uwierzytelnienia."),
            409: OpenApiResponse(description="Brak wolnych miejsc (pula wyprzedana)."),
        },
    )
    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated])
    def book(self, request, pk=None):
        """
        Transakcyjna rezerwacja biletu zabezpieczona przed wyścigiem danych (Overbooking).
        """
        target_event = self.get_object()
        with transaction.atomic():
            # Blokujemy wiersz wydarzenia w bazie na czas trwania transakcji
            event = Event.objects.select_for_update().get(pk=target_event.pk)

            if not event.is_published:
                return Response(
                    {"error": "Nie można zarezerwować biletu na nieopublikowane wydarzenie."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Sprawdzenie, czy użytkownik posiada już aktywny bilet
            existing_ticket = Ticket.objects.filter(
                event=event,
                user=request.user,
            ).first()

            if existing_ticket and existing_ticket.status in ['reserved', 'confirmed', 'used']:
                return Response(
                    {"error": "Posiadasz już aktywny bilet na to wydarzenie."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Weryfikacja dostępności miejsc
            active_tickets_count = event.tickets.filter(
                status__in=['reserved', 'confirmed', 'used']
            ).count()

            if active_tickets_count >= event.capacity:
                return Response(
                    {"error": "Brak wolnych miejsc na to wydarzenie (pula wyprzedana)."},
                    status=status.HTTP_409_CONFLICT,
                )

            # Jeśli wcześniej użytkownik miał anulowany bilet, reaktywujemy go; w przeciwnym razie tworzymy nowy
            if existing_ticket and existing_ticket.status == 'cancelled':
                existing_ticket.status = 'confirmed'
                existing_ticket.save(update_fields=['status'])
                ticket = existing_ticket
            else:
                ticket = Ticket.objects.create(
                    event=event,
                    user=request.user,
                    status='confirmed',
                )

        serializer = TicketSerializer(ticket)
        return Response(
            {
                "message": "Rezerwacja zakończona sukcesem!",
                "ticket": serializer.data,
            },
            status=status.HTTP_201_CREATED,
        )

    # GET /events/api/v1/events/{id}/stats/
    @extend_schema(
        summary="Raport analityczny wydarzenia",
        description=(
            "Zwraca szczegółowy raport sprzedaży biletów, frekwencji na wejściu (check-in), "
            "przychodu oraz średniej oceny wydarzenia dla organizatora lub administratora."
        ),
        responses={
            200: OpenApiResponse(description="Statystyki sprzedaży, frekwencji i ocen wydarzenia."),
            401: OpenApiResponse(description="Brak uwierzytelnienia."),
            403: OpenApiResponse(description="Brak uprawnień (wymagany organizator wydarzenia lub administrator)."),
        },
    )
    @action(
        detail=True,
        methods=['get'],
        permission_classes=[permissions.IsAuthenticated, IsOrganizerOrReadOnly],
    )
    def stats(self, request, pk=None):
        """
        Szczegółowy raport sprzedaży, frekwencji na wejściu (check-in) oraz ocen wydarzenia.
        """
        event = self.get_object()

        ticket_metrics = event.tickets.aggregate(
            active_count=Count('id', filter=Q(status__in=['confirmed', 'used'])),
            checked_in_count=Count('id', filter=Q(status='used')),
            cancelled_count=Count('id', filter=Q(status='cancelled')),
        )
        review_metrics = event.reviews.aggregate(
            average_rating=Avg('rating'),
            reviews_count=Count('id'),
        )

        tickets_sold = ticket_metrics['active_count']
        total_revenue = tickets_sold * event.price
        occupancy_rate = round((tickets_sold / event.capacity) * 100, 2) if event.capacity > 0 else 0.0

        return Response(
            {
                "event_id": event.id,
                "title": event.title,
                "capacity": event.capacity,
                "tickets_sold": tickets_sold,
                "checked_in_attendees": ticket_metrics['checked_in_count'],
                "cancelled_tickets": ticket_metrics['cancelled_count'],
                "available_seats": max(0, event.capacity - tickets_sold),
                "occupancy_rate_percent": occupancy_rate,
                "total_revenue_pln": float(total_revenue),
                "reviews_count": review_metrics['reviews_count'],
                "average_rating": round(review_metrics['average_rating'], 2)
                if review_metrics['average_rating']
                else None,
            },
            status=status.HTTP_200_OK,
        )

    # POST /events/api/v1/events/{id}/reschedule/
    @extend_schema(
        summary="Zmiana terminu wydarzenia",
        description=(
            "Transakcyjna zmiana daty wydarzenia przez organizatora z blokadą select_for_update() "
            "oraz wyliczeniem liczby potwierdzonych uczestników dotkniętych zmianą."
        ),
        request=RescheduleEventSerializer,
        responses={
            200: OpenApiResponse(description="Termin wydarzenia został przeniesiony."),
            400: OpenApiResponse(description="Nieprawidłowy format daty lub termin nie jest w przyszłości."),
            401: OpenApiResponse(description="Brak uwierzytelnienia."),
            403: OpenApiResponse(description="Brak uprawnień (wymagany organizator wydarzenia lub administrator)."),
        },
    )
    @action(
        detail=True,
        methods=['post'],
        permission_classes=[permissions.IsAuthenticated, IsOrganizerOrReadOnly],
    )
    def reschedule(self, request, pk=None):
        """
        Transakcyjna zmiana terminu wydarzenia na nową datę w przyszłości.
        """
        target_event = self.get_object()
        serializer = RescheduleEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_date = serializer.validated_data['new_date']

        with transaction.atomic():
            event = Event.objects.select_for_update().get(pk=target_event.pk)
            old_date = event.date
            event.date = new_date
            event.save(update_fields=['date', 'updated_at'])
            affected_tickets = event.tickets.filter(status='confirmed').count()

        return Response(
            {
                "message": f"Termin wydarzenia '{event.title}' został pomyślnie przeniesiony.",
                "old_date": old_date,
                "new_date": event.date,
                "affected_participants_count": affected_tickets,
            },
            status=status.HTTP_200_OK,
        )


class TicketViewSet(viewsets.ModelViewSet):
    """
    Endpoint biletów użytkownika oraz biletów na wydarzenia organizowane przez użytkownika.
    """

    serializer_class = TicketSerializer
    permission_classes = [permissions.IsAuthenticated, IsTicketOwnerOrEventOrganizer]

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Ticket.objects.none()
        user = self.request.user
        base_qs = Ticket.objects.select_related('event', 'event__organizer', 'user')
        if user.is_staff:
            return base_qs.all()
        # Użytkownik widzi swoje bilety ORAZ bilety kupione na organizowane przez niego wydarzenia
        return base_qs.filter(Q(user=user) | Q(event__organizer=user))

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def destroy(self, request, *args, **kwargs):
        """Blokada fizycznego usuwania biletów z bazy danych."""
        return Response(
            {"error": "Fizyczne usuwanie biletów jest zablokowane. Użyj akcji /cancel/."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    # POST /events/api/v1/tickets/{id}/check_in/
    @extend_schema(
        summary="Weryfikacja biletu na wejściu (check-in)",
        description="Zmiana statusu potwierdzonego biletu na 'used' przez organizatora wydarzenia lub administratora.",
        request=None,
        responses={
            200: TicketSerializer,
            400: OpenApiResponse(description="Bilet jest anulowany, już wykorzystany lub niepotwierdzony."),
            403: OpenApiResponse(description="Tylko organizator wydarzenia lub administrator może wykonać check-in."),
        },
    )
    @action(detail=True, methods=['post'])
    def check_in(self, request, pk=None):
        """Weryfikacja biletu na wejściu przez organizatora wydarzenia lub administratora."""
        ticket = self.get_object()
        if not (ticket.event.organizer == request.user or request.user.is_staff):
            return Response(
                {"error": "Tylko organizator wydarzenia może zweryfikować bilet na wejściu."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if ticket.status == 'cancelled':
            return Response(
                {"error": "Nie można zweryfikować anulowanego biletu."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if ticket.status == 'used':
            return Response(
                {"error": "Ten bilet został już wcześniej wykorzystany na wejściu."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if ticket.status != 'confirmed':
            return Response(
                {"error": "Można zweryfikować wyłącznie potwierdzony bilet."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ticket.status = 'used'
        ticket.save(update_fields=['status'])
        serializer = self.get_serializer(ticket)
        return Response(serializer.data, status=status.HTTP_200_OK)

    # POST /events/api/v1/tickets/{id}/cancel/
    @extend_schema(
        summary="Anulowanie biletu",
        description="Anulowanie biletu przez jego właściciela najpóźniej na 24 godziny przed rozpoczęciem wydarzenia.",
        request=None,
        responses={
            200: TicketSerializer,
            400: OpenApiResponse(description="Mniej niż 24h do wydarzenia albo bilet został już anulowany lub użyty."),
            403: OpenApiResponse(description="Tylko właściciel biletu lub administrator może go anulować."),
        },
    )
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """Anulowanie biletu przez właściciela najpóźniej na 24h przed wydarzeniem."""
        ticket = self.get_object()
        if not (ticket.user == request.user or request.user.is_staff):
            return Response(
                {"error": "Tylko właściciel biletu może go anulować."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if ticket.event.date <= timezone.now() + timedelta(hours=24):
            return Response(
                {"error": "Nie można anulować biletu na mniej niż 24 godziny przed rozpoczęciem wydarzenia."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if ticket.status == 'cancelled':
            return Response(
                {"error": "Ten bilet został już anulowany."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if ticket.status == 'used':
            return Response(
                {"error": "Nie można anulować już wykorzystanego biletu."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ticket.status = 'cancelled'
        ticket.save(update_fields=['status'])
        serializer = self.get_serializer(ticket)
        return Response(serializer.data, status=status.HTTP_200_OK)


class EventReviewViewSet(viewsets.ModelViewSet):
    """
    Endpoint recenzji wydarzeń z kontrolą posiadania potwierdzonego biletu i własności recenzji.
    """

    serializer_class = EventReviewSerializer
    permission_classes = [
        permissions.IsAuthenticatedOrReadOnly,
        HasConfirmedTicketForEvent,
        IsReviewAuthorOrReadOnly,
    ]

    def get_queryset(self):
        queryset = EventReview.objects.select_related('event', 'user').all()
        event_id = self.request.query_params.get('event')
        if event_id is not None and event_id != '':
            if not event_id.isdigit():
                return queryset.none()
            queryset = queryset.filter(event_id=int(event_id))
        return queryset

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
