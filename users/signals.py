"""Alimentation automatique du journal d'activité."""
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import post_delete, post_save

from .journal import enregistrer_session, journaliser, requete_courante
from .models import SessionUtilisateur, Utilisateur

# modèle -> (champ du propriétaire, libellé, attribut affiché)
CONTENUS = {
    'spots.Avis': ('user', 'Avis', 'lieu'),
    'spots.Photo': ('user', 'Photo', 'lieu'),
    'spots.Lieu': ('proprietaire', 'Lieu', 'nom'),
    'spots.Signalement': ('user', 'Signalement', 'lieu'),
    'spots.Revendication': ('user', 'Revendication', 'lieu'),
    'itineraries.Itineraire': ('user', 'Itinéraire', 'titre'),
    'events.Evenement': ('cree_par', 'Événement', 'titre'),
    'events.OffrePromotion': ('cree_par', 'Offre', 'titre'),
    'events.ReservationBillet': ('utilisateur', 'Réservation', 'evenement'),
}


def _sur_connexion(sender, request, user, **kwargs):
    if request is not None and hasattr(request, 'session'):
        enregistrer_session(request, user)
    journaliser('CONNEXION', user=user, acteur=user, request=request)


def _sur_deconnexion(sender, request, user, **kwargs):
    if user is None:
        return
    if request is not None and request.session.session_key:
        SessionUtilisateur.objects.filter(session_key=request.session.session_key).delete()
    journaliser('DECONNEXION', user=user, acteur=user, request=request)


def _sur_echec(sender, credentials, request=None, **kwargs):
    identifiant = str(credentials.get('username') or '')[:150]
    journaliser(
        'ECHEC_CONNEXION', user=Utilisateur.objects.filter(username=identifiant).first(),
        identifiant=identifiant or '(vide)', request=request,
    )


def _journaliser_contenu(action, instance):
    champ, libelle, attribut = CONTENUS[instance._meta.label]
    objet = getattr(instance, attribut) or f"n° {instance.pk}"
    journaliser(action, user=getattr(instance, champ), description=f"{libelle} : {objet}")


def _sur_creation(sender, instance, created, raw=False, **kwargs):
    # Seules les actions faites depuis le site sont journalisées, pas les scripts de peuplement
    if created and not raw and requete_courante.get() is not None:
        _journaliser_contenu('CREATION', instance)


def _sur_suppression(sender, instance, origin=None, **kwargs):
    # `origin` distingue une suppression directe d'un effet de cascade
    if origin is instance and requete_courante.get() is not None:
        _journaliser_contenu('SUPPRESSION', instance)


def enregistrer():
    from django.apps import apps

    user_logged_in.connect(_sur_connexion, dispatch_uid='journal_connexion')
    user_logged_out.connect(_sur_deconnexion, dispatch_uid='journal_deconnexion')
    user_login_failed.connect(_sur_echec, dispatch_uid='journal_echec')
    for label in CONTENUS:
        modele = apps.get_model(label)
        post_save.connect(_sur_creation, sender=modele, dispatch_uid=f'journal_creation_{label}')
        post_delete.connect(_sur_suppression, sender=modele, dispatch_uid=f'journal_suppression_{label}')
