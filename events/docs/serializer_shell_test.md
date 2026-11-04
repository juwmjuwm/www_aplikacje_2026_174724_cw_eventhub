# Dokumentacja testu serializacji i deserializacji (`EventSerializer`)

---

## 1. Pomyślna serializacja obiektu `Event` do formatu JSON

### Polecenia w powłoce i rzeczywisty wynik:

```python
>>> import io
>>> from events.models import Event, Category
>>> from events.serializers import EventSerializer
>>> from rest_framework.renderers import JSONRenderer
>>> from rest_framework.parsers import JSONParser

>>> # Pobranie pierwszego wydarzenia z bazy danych
>>> event = Event.objects.first()
>>> event
<Event: Django Conference 2026 (2026-12-04 11:51)>

>>> # Inicjalizacja serializatora obiektem modelu
>>> serializer = EventSerializer(event)

>>> # 1. serializer.data zwraca natywny słownik Pythona:
>>> serializer.data
{'id': 1, 'title': 'Django Conference 2026', 'slug': 'django-conference-2026', 'category_id': 1, 'organizer_id': 1, 'description': 'Og\xf3lnopolska konferencja po\u015bwi\u0119cona frameworkowi Django i ekosystemowi Pythona.', 'location': 'Warszawa, ul. Z\u0142ota 44', 'date': '2026-12-04T11:51:57.762147Z', 'capacity': 250, 'price': '199.99', 'is_published': True, 'created_at': '2026-11-04T11:51:57.762721Z'}

>>> # 2. JSONRenderer renderuje słownik do postaci surowego ciągu bajtów JSON:
>>> json_bytes = JSONRenderer().render(serializer.data)
>>> json_bytes
b'{"id":1,"title":"Django Conference 2026","slug":"django-conference-2026","category_id":1,"organizer_id":1,"description":"Og\\xc3\\xb3lnopolska konferencja po\\xc5\\x9bwi\\xc4\\x99cona frameworkowi Django i ekosystemowi Pythona.","location":"Warszawa, ul. Z\\xc5\\x82ota 44","date":"2026-12-04T11:51:57.762147Z","capacity":250,"price":"199.99","is_published":true,"created_at":"2026-11-04T11:51:57.762721Z"}'
```

---

## 2. Pomyślna deserializacja z poprawnym utworzeniem nowego obiektu w bazie danych

### Polecenia w powłoce i rzeczywisty wynik:

```python
>>> # Symulacja odebrania strumienia JSON z żądania HTTP
>>> stream = io.BytesIO(json_bytes)
>>> data = JSONParser().parse(stream)

>>> # Modyfikacja danych wejściowych, aby stworzyć nowe wydarzenie
>>> data['title'] = "Nowe Warsztaty Pythona"
>>> data['slug'] = "nowe-warsztaty-pythona"

>>> # Inicjalizacja deserializatora parametrem data=...
>>> deserializer = EventSerializer(data=data)

>>> # Wywołanie walidacji
>>> deserializer.is_valid()
True

>>> # Zwalidowane dane przekształcone na odpowiednie typy (np. obiekty modeli, Decimal, datetime)
>>> deserializer.validated_data
{'title': 'Nowe Warsztaty Pythona', 'slug': 'nowe-warsztaty-pythona', 'category': <Category: Technologia>, 'organizer': <User: admin>, 'description': 'Og\xf3lnopolska konferencja po\u015bwi\u0119cona frameworkowi Django i ekosystemowi Pythona.', 'location': 'Warszawa, ul. Z\u0142ota 44', 'date': datetime.datetime(2026, 12, 4, 11, 51, 57, 762147, tzinfo=zoneinfo.ZoneInfo(key='UTC')), 'capacity': 250, 'price': Decimal('199.99'), 'is_published': True}

>>> # Zapis nowego rekordu do bazy danych
>>> new_event = deserializer.save()
>>> new_event.id
2

>>> # Weryfikacja obecności nowego rekordu w bazie danych
>>> Event.objects.filter(id=new_event.id).values('id', 'title', 'slug', 'category_id', 'organizer_id')
<QuerySet [{'id': 2, 'title': 'Nowe Warsztaty Pythona', 'slug': 'nowe-warsztaty-pythona', 'category_id': 1, 'organizer_id': 1}]>
```

---

## 3. Próba deserializacji z niepoprawnymi danymi i obsługa błędów

### Przypadek A: Brak kategorii (`category_id`) oraz niepoprawny format daty (`date`)

#### Polecenia w powłoce i rzeczywisty wynik:

```python
>>> invalid_data_1 = {
...     'title': 'Wydarzenie z błędami',
...     'slug': 'wydarzenie-z-bledami',
...     'organizer_id': 1,
...     'description': 'Opis wydarzenia testowego',
...     'location': 'Kraków, Rynek Główny',
...     'date': '2026-99-99 25:99',  # niepoprawny format daty
...     'capacity': 50,
...     'price': '0.00',
...     # celowo pominięto pole 'category_id'
... }

>>> bad_serializer_1 = EventSerializer(data=invalid_data_1)
>>> bad_serializer_1.is_valid()
False

>>> bad_serializer_1.errors
{
    'category_id': [ErrorDetail(string='This field is required.', code='required')],
    'date': [ErrorDetail(string='Datetime has wrong format. Use one of these formats instead: YYYY-MM-DDThh:mm[:ss[.uuuuuu]][+HH:MM|-HH:MM|Z].', code='invalid')]
}
```

### Przypadek B: Złożony zestaw błędów (pusty tytuł, niepoprawny slug, ujemna pojemność, brak wymaganych relacji)

#### Polecenia w powłoce i rzeczywisty wynik:

```python
>>> invalid_data_2 = {
...     'title': '',
...     'slug': 'zly slug ze spacjami i wykrzyknikiem!',
...     'date': 'niepoprawna-data',
...     'capacity': -10,
... }

>>> bad_serializer_2 = EventSerializer(data=invalid_data_2)
>>> bad_serializer_2.is_valid()
False

>>> bad_serializer_2.errors
{
    'title': [ErrorDetail(string='This field may not be blank.', code='blank')],
    'slug': [ErrorDetail(string='Enter a valid "slug" consisting of letters, numbers, underscores or hyphens.', code='invalid')],
    'category_id': [ErrorDetail(string='This field is required.', code='required')],
    'organizer_id': [ErrorDetail(string='This field is required.', code='required')],
    'description': [ErrorDetail(string='This field is required.', code='required')],
    'location': [ErrorDetail(string='This field is required.', code='required')],
    'date': [ErrorDetail(string='Datetime has wrong format. Use one of these formats instead: YYYY-MM-DDThh:mm[:ss[.uuuuuu]][+HH:MM|-HH:MM|Z].', code='invalid')],
    'capacity': [ErrorDetail(string='Ensure this value is greater than or equal to 1.', code='min_value')]
}
```
