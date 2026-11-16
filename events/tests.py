from datetime import timedelta

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import Category, Event, OrganizerProfile, Ticket


class Lab7AuthAndProfileTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='organizer1',
            email='org1@example.com',
            password='StrongPassword123!',
            first_name='Jan',
            last_name='Kowalski',
        )
        OrganizerProfile.objects.create(user=self.user, company_name='EventCo')

        self.other_user = User.objects.create_user(
            username='organizer2',
            email='org2@example.com',
            password='StrongPassword123!',
        )
        OrganizerProfile.objects.create(user=self.other_user, company_name='OtherCo')

        self.category = Category.objects.create(name='Konferencje', slug='konferencje')

    def test_register_creates_user_and_profile(self):
        url = reverse('events:api-register')
        payload = {
            'username': 'newuser',
            'email': 'newuser@example.com',
            'password': 'VeryStrongPassword123!',
            'password_confirm': 'VeryStrongPassword123!',
            'company_name': 'TechMeet',
        }
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created_user = User.objects.get(username='newuser')
        self.assertEqual(created_user.profile.company_name, 'TechMeet')

    def test_custom_jwt_claims_and_user_payload(self):
        url = reverse('token_obtain_pair')
        response = self.client.post(
            url,
            {'username': 'organizer1', 'password': 'StrongPassword123!'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)
        self.assertEqual(
            response.data['user'],
            {
                'id': self.user.id,
                'username': 'organizer1',
                'email': 'org1@example.com',
            },
        )
        token = AccessToken(response.data['access'])
        self.assertEqual(token['username'], 'organizer1')
        self.assertEqual(token['email'], 'org1@example.com')
        self.assertEqual(token['is_staff'], False)

    def test_current_user_profile_retrieve_and_update(self):
        url = reverse('events:api-current-user')
        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.user)
        get_resp = self.client.get(url)
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.data['username'], 'organizer1')
        self.assertEqual(get_resp.data['profile']['company_name'], 'EventCo')

        patch_resp = self.client.patch(
            url,
            {
                'first_name': 'Adam',
                'email': 'adam@example.com',
                'profile': {
                    'company_name': 'EventCo Pro',
                    'bio': 'Organizator konferencji',
                    'website': 'https://eventco.example.com',
                    'is_verified': True,
                },
            },
            format='json',
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Adam')
        self.assertEqual(self.user.email, 'adam@example.com')
        self.assertEqual(self.user.profile.company_name, 'EventCo Pro')
        self.assertEqual(self.user.profile.bio, 'Organizator konferencji')
        self.assertEqual(self.user.profile.website, 'https://eventco.example.com')
        self.assertFalse(self.user.profile.is_verified)

    def test_change_password(self):
        url = reverse('events:api-change-password')
        self.client.force_authenticate(user=self.user)

        wrong_old = self.client.post(
            url,
            {'old_password': 'WrongPassword!', 'new_password': 'NewStrongPassword123!'},
            format='json',
        )
        self.assertEqual(wrong_old.status_code, status.HTTP_400_BAD_REQUEST)

        same_pw = self.client.post(
            url,
            {'old_password': 'StrongPassword123!', 'new_password': 'StrongPassword123!'},
            format='json',
        )
        self.assertEqual(same_pw.status_code, status.HTTP_400_BAD_REQUEST)

        ok_resp = self.client.post(
            url,
            {'old_password': 'StrongPassword123!', 'new_password': 'NewStrongPassword123!'},
            format='json',
        )
        self.assertEqual(ok_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_resp.data, {'message': 'Hasło zostało pomyślnie zmienione.'})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewStrongPassword123!'))

    def test_my_organized_events_and_filter(self):
        now = timezone.now()
        pub_event = Event.objects.create(
            title='Opublikowane',
            slug='opublikowane',
            category=self.category,
            organizer=self.user,
            description='Opis wydarzenia dłuższego niż dwadzieścia znaków.',
            location='Warszawa',
            date=now + timedelta(days=5),
            capacity=50,
            is_published=True,
        )
        draft_event = Event.objects.create(
            title='Szkic roboczy',
            slug='szkic-roboczy',
            category=self.category,
            organizer=self.user,
            description='Krótki opis szkicu',
            location='Kraków',
            date=now + timedelta(days=10),
            capacity=30,
            is_published=False,
        )
        Event.objects.create(
            title='Cudze wydarzenie',
            slug='cudze-wydarzenie',
            category=self.category,
            organizer=self.other_user,
            description='Opis wydarzenia dłuższego niż dwadzieścia znaków.',
            location='Gdańsk',
            date=now + timedelta(days=20),
            capacity=100,
            is_published=True,
        )

        url = reverse('events:event-my-organized')
        self.client.force_authenticate(user=self.user)

        resp_all = self.client.get(url)
        self.assertEqual(resp_all.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in resp_all.data], [draft_event.id, pub_event.id])

        resp_drafts = self.client.get(url, {'is_published': 'false'})
        self.assertEqual(resp_drafts.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in resp_drafts.data], [draft_event.id])

    def test_ticket_isolation(self):
        event = Event.objects.create(
            title='Konferencja Django',
            slug='konferencja-django',
            category=self.category,
            organizer=self.other_user,
            description='Opis wydarzenia dłuższego niż dwadzieścia znaków.',
            location='Warszawa',
            date=timezone.now() + timedelta(days=5),
            capacity=50,
            is_published=True,
        )
        tickets_url = reverse('events:ticket-list')

        self.client.force_authenticate(user=self.user)
        create_resp = self.client.post(tickets_url, {'event': event.id}, format='json')
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Ticket.objects.filter(user=self.user).count(), 1)

        self.client.force_authenticate(user=self.other_user)
        other_list = self.client.get(tickets_url)
        self.assertEqual(other_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(other_list.data), 0)
