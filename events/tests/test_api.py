from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from events.models import Category, Event, Tag, Ticket


class EventHubAPITestCase(APITestCase):
    def setUp(self):
        self.organizer = User.objects.create_user(username='organizer', password='SafePassword123!')
        self.attendee = User.objects.create_user(username='attendee', password='SafePassword123!')

        self.category = Category.objects.create(name="Technologia", slug="technologia")
        self.tag = Tag.objects.create(name="Python", slug="python")

        self.event = Event.objects.create(
            title="Warsztaty Django 6",
            slug="warsztaty-django-6",
            category=self.category,
            organizer=self.organizer,
            description="Intensywny warsztat architektury backendowej w Pythonie.",
            location="Olsztyn, ul. Słoneczna 54",
            date=timezone.now() + timedelta(days=7),
            capacity=2,
            price=Decimal('100.00'),
            is_published=True,
        )
        self.event.tags.add(self.tag)

    def test_get_event_list_anonymous(self):
        """Użytkownik niezalogowany otrzymuje paginowaną listę opublikowanych wydarzeń (200 OK)."""
        response = self.client.get('/events/api/v1/events/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['title'], "Warsztaty Django 6")

    def test_create_event_unauthorized(self):
        """Próba utworzenia wydarzenia bez tokena JWT kończy się błędem 401 Unauthorized."""
        payload = {
            "title": "Nieautoryzowany Meetup",
            "slug": "nieautoryzowany-meetup",
            "category": self.category.id,
            "description": "Szczegółowy opis wydarzenia powyzej dwudziestu znakow.",
            "location": "Warszawa",
            "date": (timezone.now() + timedelta(days=5)).isoformat(),
            "capacity": 20,
            "price": "0.00",
        }
        response = self.client.post('/events/api/v1/events/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_book_ticket_flow_and_overbooking_protection(self):
        """Testuje pełny proces rezerwacji biletu oraz blokadę overbookingu (409 Conflict)."""
        book_url = f'/events/api/v1/events/{self.event.id}/book/'

        # 1. Pierwszy uczestnik rezerwuje miejsce (201 Created)
        self.client.force_authenticate(user=self.attendee)
        res1 = self.client.post(book_url)
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        # 2. Ponowna próba rezerwacji przez tę samą osobę jest blokowana (400 Bad Request)
        res2 = self.client.post(book_url)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. Drugi uczestnik rezerwuje ostatnie, 2. miejsce (201 Created)
        user2 = User.objects.create_user(username='user2', password='SafePassword123!')
        self.client.force_authenticate(user=user2)
        res3 = self.client.post(book_url)
        self.assertEqual(res3.status_code, status.HTTP_201_CREATED)

        # 4. Trzeci uczestnik odbija się od wyprzedanej puli miejsc (409 Conflict)
        user3 = User.objects.create_user(username='user3', password='SafePassword123!')
        self.client.force_authenticate(user=user3)
        res4 = self.client.post(book_url)
        self.assertEqual(res4.status_code, status.HTTP_409_CONFLICT)

    def test_update_event_by_non_organizer_returns_403(self):
        """Użytkownik niebędący organizatorem otrzymuje 403 Forbidden przy próbie PATCH wydarzenia."""
        self.client.force_authenticate(user=self.attendee)
        response = self.client.patch(
            f'/events/api/v1/events/{self.event.id}/',
            {'price': '250.00'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.event.refresh_from_db()
        self.assertEqual(self.event.price, Decimal('100.00'))

    def test_filter_events_by_price_range_and_available_seats(self):
        """Filtracja po przedziale cenowym i dostępności miejsc zwraca właściwe wydarzenia."""
        sold_out_event = Event.objects.create(
            title="Wyprzedany Kurs Pythona",
            slug="wyprzedany-kurs-pythona",
            category=self.category,
            organizer=self.organizer,
            description="Intensywny kurs programowania w Pythonie z praktyką.",
            location="Kraków",
            date=timezone.now() + timedelta(days=10),
            capacity=1,
            price=Decimal('120.00'),
            is_published=True,
        )
        Ticket.objects.create(event=sold_out_event, user=self.attendee, status='confirmed')

        Event.objects.create(
            title="Droga Konferencja Architektury",
            slug="droga-konferencja-architektury",
            category=self.category,
            organizer=self.organizer,
            description="Dwudniowa konferencja poświęcona architekturze rozproszonej.",
            location="Warszawa",
            date=timezone.now() + timedelta(days=14),
            capacity=50,
            price=Decimal('300.00'),
            is_published=True,
        )

        response = self.client.get(
            '/events/api/v1/events/?min_price=50&max_price=150&has_available_seats=true'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.event.id)

    def test_review_event_requires_confirmed_ticket(self):
        """Użytkownik bez biletu otrzymuje 403, a po rezerwacji biletu może dodać recenzję (201)."""
        self.client.force_authenticate(user=self.attendee)
        review_payload = {
            'event': self.event.id,
            'rating': 5,
            'comment': 'Świetne warsztaty i bardzo praktyczne przykłady!',
        }

        resp_without_ticket = self.client.post('/events/api/v1/reviews/', review_payload, format='json')
        self.assertEqual(resp_without_ticket.status_code, status.HTTP_403_FORBIDDEN)

        book_resp = self.client.post(f'/events/api/v1/events/{self.event.id}/book/')
        self.assertEqual(book_resp.status_code, status.HTTP_201_CREATED)

        resp_with_ticket = self.client.post('/events/api/v1/reviews/', review_payload, format='json')
        self.assertEqual(resp_with_ticket.status_code, status.HTTP_201_CREATED)

    def test_cancel_ticket_less_than_24h_before_event_fails(self):
        """Anulowanie biletu na mniej niż 24h przed wydarzeniem zwraca 400 i nie zmienia statusu."""
        soon_event = Event.objects.create(
            title="Szybki Meetup Wieczorny",
            slug="szybki-meetup-wieczorny",
            category=self.category,
            organizer=self.organizer,
            description="Wieczorne spotkanie społeczności programistów Pythona.",
            location="Gdańsk",
            date=timezone.now() + timedelta(hours=12),
            capacity=10,
            price=Decimal('50.00'),
            is_published=True,
        )

        self.client.force_authenticate(user=self.attendee)
        book_resp = self.client.post(f'/events/api/v1/events/{soon_event.id}/book/')
        self.assertEqual(book_resp.status_code, status.HTTP_201_CREATED)
        ticket_id = book_resp.data['ticket']['id']

        cancel_resp = self.client.post(f'/events/api/v1/tickets/{ticket_id}/cancel/')
        self.assertEqual(cancel_resp.status_code, status.HTTP_400_BAD_REQUEST)

        ticket = Ticket.objects.get(pk=ticket_id)
        self.assertEqual(ticket.status, 'confirmed')
