from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied


class StatutCompteBackend(ModelBackend):
    """Backend standard qui limite la force brute et lève automatiquement une suspension arrivée à échéance."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        from .limites import connexion_bloquee
        if connexion_bloquee(request, username):  # protège aussi la page de connexion de l'admin Django
            raise PermissionDenied
        return super().authenticate(request, username=username, password=password, **kwargs)

    def user_can_authenticate(self, user):
        if user.suspension_expiree:
            from .cycle_vie import lever_suspension_expiree
            lever_suspension_expiree(user)
        return super().user_can_authenticate(user)
