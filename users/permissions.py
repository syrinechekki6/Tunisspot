"""Règles d'accès du module Gestion des Utilisateurs."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from spots.permissions import is_admin

SUSPENDRE = 'suspendre_utilisateur'
EXPORTER = 'exporter_utilisateurs'
RISQUE = 'voir_score_risque'
JOURNAL = 'voir_journal'
PERMISSIONS_DELEGABLES = (SUSPENDRE, EXPORTER, RISQUE, JOURNAL)


def a_permission(user, code):
    """L'administrateur a tout ; un modérateur n'a que ce qui lui a été délégué ; les autres rien."""
    if is_admin(user):
        return True
    return user.is_authenticated and user.role == 'MODERATEUR' and user.has_perm(f'users.{code}')


def acces_gestion(user):
    return is_admin(user) or any(a_permission(user, code) for code in PERMISSIONS_DELEGABLES)


def peut_agir_sur(acteur, cible):
    """Hiérarchie : personne n'agit sur soi-même ; admins et super-utilisateurs relèvent du super-utilisateur ;
    un modérateur n'agit pas sur un autre modérateur."""
    if acteur.pk == cible.pk:
        return False
    if acteur.is_superuser:
        return True
    if cible.is_superuser or cible.is_staff or cible.role == 'ADMIN':
        return False
    return is_admin(acteur) or cible.role != 'MODERATEUR'


def permission_requise(code=None):
    """Décorateur de vue. Sans `code` : accès au module ; 'admin' : administrateur uniquement."""
    def decorateur(vue):
        @login_required
        @wraps(vue)
        def enveloppe(request, *args, **kwargs):
            if code == 'admin':
                autorise = is_admin(request.user)
            elif code:
                autorise = a_permission(request.user, code)
            else:
                autorise = acces_gestion(request.user)
            if not autorise:
                messages.error(request, "Accès refusé : vous n'avez pas la permission nécessaire.")
                return redirect('spots:home')
            return vue(request, *args, **kwargs)
        return enveloppe
    return decorateur


def email_verifie_requis(vue):
    """Vue réservée aux adresses vérifiées (publication de contenu). Les administrateurs ne sont jamais bloqués.
    À placer sous @login_required."""
    @wraps(vue)
    def enveloppe(request, *args, **kwargs):
        if not (request.user.email_verifie or is_admin(request.user)):
            messages.warning(request, "Vérifiez votre adresse email pour accéder à cette fonctionnalité.")
            return redirect('users:verification_attente')
        return vue(request, *args, **kwargs)
    return enveloppe
