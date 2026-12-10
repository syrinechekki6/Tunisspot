"""Journalisation des activités et gestion des sessions (N1)."""
from contextvars import ContextVar

from django.contrib.sessions.models import Session
from django.utils import timezone

from .models import JournalActivite, SessionUtilisateur

requete_courante = ContextVar('requete_courante', default=None)


def adresse_ip(request):
    """IP du client. X-Forwarded-For n'est lu que si la connexion vient d'un proxy local (tunnel),
    et seule la dernière valeur, ajoutée par ce proxy, est retenue : les autres sont falsifiables."""
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_ipv46_address

    if request is None:
        return None
    ip = request.META.get('REMOTE_ADDR') or ''
    transmis = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if ip in ('127.0.0.1', '::1') and transmis:
        ip = transmis.split(',')[-1].strip()
    try:
        validate_ipv46_address(ip)
    except ValidationError:
        return None
    return ip


def agent_utilisateur(request):
    return (request.META.get('HTTP_USER_AGENT', '') if request is not None else '')[:300]


def decrire_appareil(agent):
    """Résumé lisible d'un User-Agent, par exemple « Chrome sur Windows »."""
    if not agent:
        return 'Appareil inconnu'
    navigateurs = (('Edg', 'Edge'), ('OPR', 'Opera'), ('Firefox', 'Firefox'), ('Chrome', 'Chrome'), ('Safari', 'Safari'))
    systemes = (('Android', 'Android'), ('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Windows', 'Windows'),
                ('Mac OS', 'macOS'), ('Linux', 'Linux'))
    navigateur = next((nom for cle, nom in navigateurs if cle in agent), 'Navigateur')
    systeme = next((nom for cle, nom in systemes if cle in agent), 'système inconnu')
    return f"{navigateur} sur {systeme}"


def journaliser(action, user=None, acteur=None, description='', identifiant='', request=None, systeme=False):
    """Enregistre une action. `user` est le compte concerné, `acteur` celui qui agit.
    `systeme` : action automatique, sans auteur même si une requête est en cours."""
    request = request if request is not None else requete_courante.get()
    if systeme:
        request = acteur = None
    elif acteur is None and request is not None:
        courant = getattr(request, 'user', None)
        acteur = courant if getattr(courant, 'is_authenticated', False) else None
    concerne = user or acteur
    return JournalActivite.objects.create(
        user=user,
        acteur=acteur,
        identifiant=(identifiant or getattr(concerne, 'username', ''))[:150],
        action=action,
        description=description[:400],
        adresse_ip=adresse_ip(request),
        agent=agent_utilisateur(request),
    )


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def enregistrer_session(request, user):
    """Crée ou rafraîchit la fiche de la session en cours."""
    if not request.session.session_key:
        request.session.save()
    SessionUtilisateur.objects.update_or_create(
        session_key=request.session.session_key,
        defaults={
            'user': user,
            'adresse_ip': adresse_ip(request),
            'agent': agent_utilisateur(request),
            'derniere_activite': timezone.now(),
        },
    )


def sessions_actives(user):
    """Sessions réellement ouvertes ; les fiches dont la session Django a expiré sont purgées."""
    fiches = SessionUtilisateur.objects.filter(user=user)
    valides = set(Session.objects.filter(
        session_key__in=fiches.values('session_key'), expire_date__gt=timezone.now()
    ).values_list('session_key', flat=True))
    fiches.exclude(session_key__in=valides).delete()
    return SessionUtilisateur.objects.filter(user=user)


def fermer_sessions(user, sauf=None, fiche_id=None):
    """Ferme les sessions de `user` (toutes, toutes sauf `sauf`, ou une seule) et retourne leur nombre."""
    fiches = SessionUtilisateur.objects.filter(user=user)
    if fiche_id is not None:
        fiches = fiches.filter(pk=fiche_id)
    cles = set(fiches.values_list('session_key', flat=True))
    cles.discard(sauf)
    nombre = Session.objects.filter(session_key__in=cles, expire_date__gt=timezone.now()).count()
    Session.objects.filter(session_key__in=cles).delete()
    SessionUtilisateur.objects.filter(session_key__in=cles).delete()
    return nombre
