"""Cycle de vie des comptes (N2). Toute modification de statut, de rôle ou de permission passe par ici."""
from django.contrib.auth.models import Permission
from django.db import transaction
from django.utils import timezone

from spots.permissions import is_admin

from .journal import fermer_sessions, journaliser
from .models import Notification, Utilisateur
from .permissions import PERMISSIONS_DELEGABLES, SUSPENDRE, a_permission, peut_agir_sur

CHAMPS_STATUT = ['statut_compte', 'suspension_motif', 'suspension_fin', 'is_active']


class ActionInterdite(Exception):
    """Action refusée ; le message est destiné à l'administrateur."""


def _verifier(acteur, cible, autorise):
    if not autorise:
        raise ActionInterdite("vous n'avez pas la permission nécessaire")
    if not peut_agir_sur(acteur, cible):
        raise ActionInterdite("ce compte est protégé (votre propre compte ou niveau hiérarchique)")


def _appliquer_statut(cible, statut, motif='', fin=None):
    cible.statut_compte = statut
    cible.suspension_motif = motif
    cible.suspension_fin = fin
    cible.is_active = statut == 'ACTIF'
    cible.save(update_fields=CHAMPS_STATUT)


@transaction.atomic
def suspendre(cible, acteur, motif, fin=None):
    _verifier(acteur, cible, a_permission(acteur, SUSPENDRE))
    motif = (motif or '').strip()
    if not motif:
        raise ActionInterdite("le motif de suspension est obligatoire")
    if fin and fin <= timezone.now():
        raise ActionInterdite("la date de fin doit être dans le futur")
    if cible.statut_compte == 'ARCHIVE':
        raise ActionInterdite("ce compte est archivé")
    _appliquer_statut(cible, 'SUSPENDU', motif[:300], fin)
    fermer_sessions(cible)
    echeance = f"jusqu'au {timezone.localtime(fin):%d/%m/%Y %H:%M}" if fin else 'sans échéance'
    journaliser('SUSPENSION', user=cible, acteur=acteur, description=f"Suspension {echeance}. Motif : {motif}")


@transaction.atomic
def reactiver(cible, acteur):
    _verifier(acteur, cible, a_permission(acteur, SUSPENDRE))
    if cible.statut_compte == 'ACTIF':
        raise ActionInterdite("ce compte est déjà actif")
    if cible.statut_compte == 'ARCHIVE' and not is_admin(acteur):
        raise ActionInterdite("seul un administrateur peut restaurer un compte archivé")
    ancien = cible.get_statut_compte_display()
    _appliquer_statut(cible, 'ACTIF')
    journaliser('REACTIVATION', user=cible, acteur=acteur, description=f"Compte réactivé (ancien statut : {ancien})")
    Notification.envoyer(cible, "Compte réactivé", "Votre compte TunisSpot est de nouveau actif.", "/users/profil/")


@transaction.atomic
def archiver(cible, acteur):
    """Remplace la suppression : connexion impossible, mais avis, lieux et historique sont conservés."""
    _verifier(acteur, cible, is_admin(acteur))
    if cible.statut_compte == 'ARCHIVE':
        raise ActionInterdite("ce compte est déjà archivé")
    _appliquer_statut(cible, 'ARCHIVE')
    fermer_sessions(cible)
    journaliser('ARCHIVAGE', user=cible, acteur=acteur, description="Compte archivé, données conservées")


@transaction.atomic
def changer_role(cible, acteur, role):
    _verifier(acteur, cible, is_admin(acteur))
    if role not in dict(Utilisateur.ROLE_CHOICES):
        raise ActionInterdite("rôle inconnu")
    if role == 'ADMIN' and not acteur.is_superuser:
        raise ActionInterdite("seul un super-utilisateur peut nommer un administrateur")
    if cible.is_superuser:
        raise ActionInterdite("le rôle d'un super-utilisateur ne peut pas être modifié ici")
    if cible.role == role:
        raise ActionInterdite("ce compte a déjà ce rôle")
    ancien = cible.get_role_display()
    cible.role = role
    if role != 'ADMIN':
        cible.is_staff = False  # is_staff donne aussi les droits d'administration
    cible.save(update_fields=['role', 'is_staff'])
    if role != 'MODERATEUR':
        cible.user_permissions.remove(*_permissions())
    journaliser('ROLE', user=cible, acteur=acteur, description=f"{ancien} → {cible.get_role_display()}")


def _permissions(codes=PERMISSIONS_DELEGABLES):
    return list(Permission.objects.filter(content_type__app_label='users', codename__in=codes))


@transaction.atomic
def definir_permissions(cible, acteur, codes):
    _verifier(acteur, cible, is_admin(acteur))
    if cible.role != 'MODERATEUR':
        raise ActionInterdite("les permissions ne se délèguent qu'aux modérateurs")
    accordees = _permissions([c for c in codes if c in PERMISSIONS_DELEGABLES])
    cible.user_permissions.remove(*_permissions())
    cible.user_permissions.add(*accordees)
    journaliser(
        'PERMISSIONS', user=cible, acteur=acteur,
        description=', '.join(p.name for p in accordees) or 'Aucune permission déléguée',
    )


@transaction.atomic
def supprimer_definitivement(cible, acteur):
    _verifier(acteur, cible, is_admin(acteur))
    if cible.statut_compte != 'ARCHIVE':
        raise ActionInterdite("archivez d'abord le compte avant toute suppression définitive")
    identifiant = cible.username
    fermer_sessions(cible)
    cible.delete()
    journaliser('COMPTE_SUPPRIME', acteur=acteur, identifiant=identifiant, description=f"Compte « {identifiant} » supprimé")


def lever_suspension_expiree(user):
    _appliquer_statut(user, 'ACTIF')
    journaliser('REACTIVATION', user=user, description="Fin automatique de la suspension", systeme=True)


def lever_suspensions_expirees():
    expirees = Utilisateur.objects.filter(statut_compte='SUSPENDU', suspension_fin__lte=timezone.now())
    for user in expirees:
        lever_suspension_expiree(user)
    return len(expirees)
