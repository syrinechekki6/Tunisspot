"""Limites anti-abus (force brute, envoi massif d'emails), calculées à partir du journal d'activité."""
from datetime import timedelta

from django.utils import timezone

from .journal import adresse_ip
from .models import JournalActivite

FENETRE_CONNEXION = timedelta(minutes=15)
ECHECS_MAX_PAR_COMPTE_ET_IP = 10
ECHECS_MAX_PAR_IP = 50

DELAI_ENTRE_VERIFICATIONS = timedelta(seconds=60)
VERIFICATIONS_MAX_PAR_JOUR = 5
DEMANDES_MDP_MAX_PAR_COMPTE = 3   # par heure
DEMANDES_MDP_MAX_PAR_IP = 10      # par heure
INSCRIPTIONS_MAX_PAR_IP = 20      # par heure


def _depuis(action, delai, **filtres):
    return JournalActivite.objects.filter(action=action, date__gt=timezone.now() - delai, **filtres)


def connexion_bloquee(request, identifiant):
    """Le blocage vise le couple compte + IP : un tiers ne peut pas verrouiller le compte d'autrui depuis ailleurs."""
    ip = adresse_ip(request)
    if ip is None:
        return False
    echecs = _depuis('ECHEC_CONNEXION', FENETRE_CONNEXION, adresse_ip=ip)
    if echecs.count() >= ECHECS_MAX_PAR_IP:
        return True
    echecs = echecs.filter(identifiant=(identifiant or '')[:150])
    remise_a_zero = JournalActivite.objects.filter(
        user__username=identifiant, action__in=('CONNEXION', 'MDP_CHANGE')).order_by('-date').first()
    if remise_a_zero:
        echecs = echecs.filter(date__gt=remise_a_zero.date)
    return echecs.count() >= ECHECS_MAX_PAR_COMPTE_ET_IP


def attente_verification(user):
    """Message expliquant pourquoi un nouvel envoi est refusé, ou chaîne vide s'il est autorisé."""
    envois = _depuis('VERIF_ENVOI', timedelta(days=1), user=user)
    if envois.filter(date__gt=timezone.now() - DELAI_ENTRE_VERIFICATIONS).exists():
        return "Un email vient d'être envoyé. Patientez une minute avant d'en demander un autre."
    if envois.count() >= VERIFICATIONS_MAX_PAR_JOUR:
        return "Nombre maximal d'emails de vérification atteint. Réessayez demain."
    return ''


def demandes_mdp_ip_depassees(request):
    ip = adresse_ip(request)
    return ip is not None and _depuis('MDP_DEMANDE', timedelta(hours=1), adresse_ip=ip).count() > DEMANDES_MDP_MAX_PAR_IP


def demandes_mdp_compte_depassees(user):
    return _depuis('MDP_LIEN', timedelta(hours=1), user=user).count() >= DEMANDES_MDP_MAX_PAR_COMPTE


def inscriptions_depassees(request):
    ip = adresse_ip(request)
    return ip is not None and _depuis('INSCRIPTION', timedelta(hours=1), adresse_ip=ip).count() >= INSCRIPTIONS_MAX_PAR_IP
