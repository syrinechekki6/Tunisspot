"""Emails du compte : vérification de l'adresse et réinitialisation du mot de passe."""
import logging
import os
from threading import Thread
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .journal import journaliser
from .limites import attente_verification
from .models import Utilisateur

logger = logging.getLogger(__name__)
SEL = 'users.verification-email'


# ---------------------------------------------------------------------------
# Adresse du site dans les liens
# ---------------------------------------------------------------------------

def base_site(request):
    """URL de base de confiance. L'en-tête Host est falsifiable : le recopier dans un email permettrait
    à un tiers de recevoir les jetons sur son propre site. Seuls les hôtes connus sont donc acceptés."""
    from spots.services import _LOCAL_HOSTNAMES, get_active_tunnel_url, get_local_lan_ip

    publique = (os.environ.get('PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
    if publique.startswith(('http://', 'https://')):
        return publique
    demandee = f'{request.scheme}://{request.get_host()}'
    hote = urlsplit(demandee).hostname
    if hote in _LOCAL_HOSTNAMES or hote == get_local_lan_ip():
        return demandee
    return get_active_tunnel_url() or 'http://127.0.0.1:8000'


# ---------------------------------------------------------------------------
# Envoi
# ---------------------------------------------------------------------------

def construire(gabarit, sujet, destinataire, contexte):
    message = EmailMultiAlternatives(sujet, render_to_string(f'emails/{gabarit}.txt', contexte), to=[destinataire])
    message.attach_alternative(render_to_string(f'emails/{gabarit}.html', contexte), 'text/html')
    return message


def envoyer(message):
    """Envoie un message ; une panne SMTP est consignée sans interrompre l'utilisateur ni révéler d'identifiant."""
    try:
        return bool(message.send())
    except Exception as erreur:
        logger.error("Envoi d'email impossible (%s). Vérifiez la configuration Gmail avec « manage.py tester_email ».",
                     type(erreur).__name__)
        return False


def envoyer_en_arriere_plan(message):
    """La réponse ne doit pas être plus lente quand le compte existe : l'envoi ne la retarde pas."""
    Thread(target=envoyer, args=(message,)).start()


# ---------------------------------------------------------------------------
# Vérification de l'adresse
# ---------------------------------------------------------------------------

def _empreinte(user):
    """Change dès que l'adresse est modifiée ou vérifiée : le lien ne sert qu'une fois, pour une seule adresse."""
    etat = f'{user.pk}|{user.email.lower()}|{user.email_verifie}|{user.email_verifie_le}'
    return salted_hmac(SEL, etat, algorithm='sha256').hexdigest()


def creer_jeton(user):
    return signing.dumps([user.pk, _empreinte(user)], salt=SEL)


def lire_jeton(jeton):
    """Retourne (utilisateur, None) ou (None, 'expire' | 'invalide')."""
    try:
        pk, empreinte = signing.loads(jeton, salt=SEL, max_age=settings.VERIFICATION_EMAIL_TIMEOUT)
    except signing.SignatureExpired:
        return None, 'expire'
    except (signing.BadSignature, ValueError, TypeError):
        return None, 'invalide'
    user = Utilisateur.objects.filter(pk=pk, is_active=True, email_verifie=False).first()
    if user is None or not constant_time_compare(_empreinte(user), empreinte):
        return None, 'invalide'
    return user, None


def confirmer_adresse(user):
    """Mise à jour conditionnelle : deux clics simultanés ne valident qu'une fois."""
    modifie = Utilisateur.objects.filter(pk=user.pk, email=user.email, email_verifie=False).update(
        email_verifie=True, email_verifie_le=timezone.now())
    if modifie:
        journaliser('EMAIL_VERIFIE', user=user, description='Adresse email confirmée')
    return bool(modifie)


def envoyer_verification(request, user):
    """Retourne (envoyé, message d'erreur)."""
    if not user.email or user.email_verifie:
        return False, "Aucune adresse à vérifier."
    refus = attente_verification(user)
    if refus:
        return False, refus
    journaliser('VERIF_ENVOI', user=user, request=request)
    lien = base_site(request) + reverse('users:verifier_email', args=[creer_jeton(user)])
    message = construire('verification_email', 'TunisSpot - Vérifiez votre adresse email', user.email, {
        'user': user, 'lien': lien, 'heures': settings.VERIFICATION_EMAIL_TIMEOUT // 3600,
    })
    if envoyer(message):
        return True, ''
    return False, "L'email n'a pas pu être envoyé pour le moment. Réessayez dans quelques minutes."
