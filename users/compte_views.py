"""Vérification de l'adresse email et récupération du mot de passe."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout, views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .emails import confirmer_adresse, envoyer_verification, lire_jeton
from .forms import MotDePasseOublieForm, NouveauMotDePasseForm
from .journal import fermer_sessions, journaliser
from .limites import demandes_mdp_ip_depassees


@login_required
def verification_attente(request):
    """« Consultez votre boîte mail » : état de la vérification et renvoi"""
    return render(request, 'users/verification_attente.html', {
        'heures': settings.VERIFICATION_EMAIL_TIMEOUT // 3600,
        'email_local': not settings.EMAIL_IS_REAL_SMTP,
    })


@login_required
@require_POST
def verification_renvoyer(request):
    """Renvoi pour le compte connecté uniquement : personne ne peut provoquer d'envoi vers l'adresse d'un autre"""
    envoye, erreur = envoyer_verification(request, request.user)
    if envoye:
        messages.success(request, "Un nouvel email de vérification vient d'être envoyé.")
    else:
        messages.warning(request, erreur)
    return redirect('users:verification_attente')


@never_cache
def verifier_email(request, jeton):
    """GET affiche la confirmation, POST valide : les robots qui préchargent les liens ne consomment pas le jeton"""
    user, erreur = lire_jeton(jeton)
    if user and request.method == 'POST':
        if confirmer_adresse(user):
            if request.user.pk == user.pk:
                request.user.refresh_from_db()  # sinon le bandeau « non vérifiée » resterait affiché
            return render(request, 'users/verification_succes.html')
        user, erreur = None, 'invalide'
    if user is None:
        return render(request, 'users/verification_invalide.html', {'expire': erreur == 'expire'}, status=400)
    return render(request, 'users/verification_confirmer.html', {'compte': user})


class MotDePasseOublie(auth_views.PasswordResetView):
    template_name = 'users/mdp_oublie.html'
    form_class = MotDePasseOublieForm
    success_url = reverse_lazy('users:mdp_oublie_envoye')

    def form_valid(self, form):
        # Réponse identique que l'adresse existe ou non, et que la limite soit atteinte ou non
        journaliser('MDP_DEMANDE', identifiant='(demande)', request=self.request, acteur=None)
        if not demandes_mdp_ip_depassees(self.request):
            form.save(request=self.request)
        return redirect(self.success_url)


class MotDePasseOublieEnvoye(auth_views.PasswordResetDoneView):
    template_name = 'users/mdp_oublie_envoye.html'
    extra_context = {'minutes': settings.PASSWORD_RESET_TIMEOUT // 60, 'email_local': not settings.EMAIL_IS_REAL_SMTP}


class MotDePasseReinitialiser(auth_views.PasswordResetConfirmView):
    """Jeton Django : signé, limité dans le temps et invalidé dès que le mot de passe change"""
    template_name = 'users/mdp_reinitialiser.html'
    form_class = NouveauMotDePasseForm
    success_url = reverse_lazy('users:mdp_termine')

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        return user if user is not None and user.is_active else None

    def form_valid(self, form):
        reponse = super().form_valid(form)
        if self.request.user == self.user:
            logout(self.request)  # l'ancienne session de ce navigateur n'est plus valable non plus
        fermer_sessions(self.user)
        journaliser('MDP_CHANGE', user=self.user, request=self.request, description='Réinitialisation par email')
        return reponse


class MotDePasseTermine(auth_views.PasswordResetCompleteView):
    template_name = 'users/mdp_termine.html'
