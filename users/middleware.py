from django.core.cache import cache

from .journal import enregistrer_session, requete_courante


class SuiviActiviteMiddleware:
    """Rend la requête accessible au journal et met à jour la dernière activité de la session."""
    INTERVALLE_SECONDES = 120

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        jeton = requete_courante.set(request)
        try:
            if request.user.is_authenticated and cache.add(
                f'suivi-session-{request.session.session_key}', 1, self.INTERVALLE_SECONDES
            ):
                enregistrer_session(request, request.user)
            return self.get_response(request)
        finally:
            requete_courante.reset(jeton)
