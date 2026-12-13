from rest_framework import permissions

from .models import Ticket


class IsAdminOrReadOnly(permissions.BasePermission):
    """
    Odczyt (GET, HEAD, OPTIONS) dostępny dla każdego.
    Modyfikacja (POST, PUT, PATCH, DELETE) wyłącznie dla administratorów (is_staff).
    """

    message = "Tylko administratorzy mogą modyfikować słowniki kategorii i tagów."

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


class IsOrganizerOrReadOnly(permissions.BasePermission):
    """
    Uprawnienie obiektowe dla modelu Event:
    - Odczyt dozwolony dla każdego.
    - Edycja, usunięcie lub akcje zarządcze tylko dla organizatora danego wydarzenia lub administratora.
    """

    message = "Nie jesteś organizatorem tego wydarzenia. Brak uprawnień do modyfikacji."

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and (obj.organizer == request.user or request.user.is_staff))


class IsTicketOwnerOrEventOrganizer(permissions.BasePermission):
    """
    Uprawnienie obiektowe dla modelu Ticket:
    Dostęp do szczegółów biletu ma jego właściciel (uczestnik),
    organizator wydarzenia, na które wystawiono bilet, oraz administrator.
    """

    message = "Dostęp do biletu posiada wyłącznie jego właściciel lub organizator wydarzenia."

    def has_object_permission(self, request, view, obj):
        if request.user.is_staff:
            return True
        return obj.user == request.user or obj.event.organizer == request.user


class IsReviewAuthorOrReadOnly(permissions.BasePermission):
    """
    Uprawnienie obiektowe dla modelu EventReview:
    - Odczyt dozwolony dla każdego.
    - Edycja (PUT/PATCH) oraz usunięcie (DELETE) wyłącznie dla autora recenzji lub administratora.
    """

    message = "Możesz edytować lub usunąć wyłącznie własną recenzję."

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and (obj.user == request.user or request.user.is_staff))


class HasConfirmedTicketForEvent(permissions.BasePermission):
    """
    Uprawnienie domenowe: recenzję wydarzenia może dodać wyłącznie użytkownik
    posiadający potwierdzony lub wykorzystany bilet na to wydarzenie.
    """

    message = "Możesz ocenić tylko to wydarzenie, na które posiadasz potwierdzony lub wykorzystany bilet."

    def has_permission(self, request, view):
        if request.method != 'POST':
            return True
        if not request.user or not request.user.is_authenticated:
            return False

        event_id = request.data.get('event')
        if not event_id:
            return False

        try:
            return Ticket.objects.filter(
                event_id=event_id,
                user=request.user,
                status__in=['confirmed', 'used'],
            ).exists()
        except (ValueError, TypeError):
            return False
