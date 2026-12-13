import django_filters
from django.db.models import Avg, Count, F, Q

from .models import Event


class EventFilter(django_filters.FilterSet):
    # Filtrowanie po przedziale cenowym (gte = greater than or equal, lte = less than or equal)
    min_price = django_filters.NumberFilter(field_name='price', lookup_expr='gte', label="Cena minimalna")
    max_price = django_filters.NumberFilter(field_name='price', lookup_expr='lte', label="Cena maksymalna")

    # Filtrowanie po przedziale dat
    date_from = django_filters.IsoDateTimeFilter(field_name='date', lookup_expr='gte', label="Data od")
    date_to = django_filters.IsoDateTimeFilter(field_name='date', lookup_expr='lte', label="Data do")

    # Filtrowanie po slugu kategorii oraz slugu tagu (relacja M2M)
    category_slug = django_filters.CharFilter(field_name='category__slug', lookup_expr='exact')
    tag = django_filters.CharFilter(field_name='tags__slug', lookup_expr='exact')

    # Szybki filtr darmowych wydarzeń (?is_free=true)
    is_free = django_filters.BooleanFilter(method='filter_is_free', label="Tylko bezpłatne")

    # Filtr dostępności wolnych miejsc (?has_available_seats=true/false)
    has_available_seats = django_filters.BooleanFilter(
        method='filter_available_seats',
        label="Tylko z wolnymi miejscami",
    )

    # Filtr minimalnej średniej oceny (?min_rating=4.0)
    min_rating = django_filters.NumberFilter(
        method='filter_min_rating',
        label="Minimalna średnia ocena",
    )

    class Meta:
        model = Event
        fields = ['category', 'organizer', 'is_published']

    def filter_is_free(self, queryset, name, value):
        if value is True:
            return queryset.filter(price=0)
        if value is False:
            return queryset.filter(price__gt=0)
        return queryset

    def filter_available_seats(self, queryset, name, value):
        if value is None:
            return queryset
        qs = queryset.annotate(
            sold_tickets=Count(
                'tickets',
                filter=Q(tickets__status__in=['reserved', 'confirmed', 'used']),
                distinct=True,
            )
        )
        if value is True:
            return qs.filter(capacity__gt=F('sold_tickets'))
        return qs.filter(capacity__lte=F('sold_tickets'))

    def filter_min_rating(self, queryset, name, value):
        if value is None:
            return queryset
        qs = queryset.annotate(avg_rating=Avg('reviews__rating'))
        return qs.filter(avg_rating__gte=value)
