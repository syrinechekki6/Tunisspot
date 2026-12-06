from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.utils.http import url_has_allowed_host_and_scheme
from .models import Utilisateur, Preference, Badge, UserBadge, JournalActivite, Notification
from .forms import ConnexionForm, GoutsForm, InscriptionForm, ProfilUpdateForm, PreferenceForm
from .emails import envoyer_verification
from .limites import inscriptions_depassees
from .journal import fermer_sessions, journaliser, sessions_actives

def user_register(request):
    if request.method == 'POST':
        form = InscriptionForm(request.POST, request.FILES)
        if inscriptions_depassees(request):
            messages.error(request, "Trop d'inscriptions depuis cette connexion. Réessayez dans une heure.")
        elif form.is_valid():
            user = form.save(commit=False)
            # Sécurité backend stricte : seuls VISITEUR ou PROPRIETAIRE (Établissement) sont autorisés
            if user.role not in ['VISITEUR', 'PROPRIETAIRE']:
                user.role = 'VISITEUR'
            user.is_staff = False
            user.is_superuser = False
            user.points = 50 # Bonus bienvenue
            user.save()

            # Create default preference
            Preference.objects.get_or_create(user=user)

            Notification.objects.create(
                user=user,
                titre="Bienvenue sur TunisSpot ! 🇹🇳",
                message="Votre compte est activé avec 50 points de bienvenue sur votre Passeport de découverte.",
                lien="/users/profil/"
            )

            journaliser('INSCRIPTION', user=user, acteur=user, description=f"Rôle : {user.get_role_display()}")
            login(request, user)
            messages.success(request, f"Bienvenue {user.username} ! Votre compte a été créé avec succès et enregistré dans la base de données (+50 points).")
            envoye, erreur = envoyer_verification(request, user)
            if not envoye:
                messages.warning(request, erreur)
            return redirect('users:verification_attente')
        else:
            messages.error(request, "Impossible de finaliser l'inscription. Veuillez corriger les erreurs indiquées ci-dessous.")
    else:
        form = InscriptionForm()

    return render(request, 'users/register.html', {'form': form})

def user_login(request):
    if request.user.is_authenticated:
        return redirect('spots:home')

    if request.method == 'POST':
        form = ConnexionForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            messages.success(request, f"Ravi de vous revoir, {user.nom or user.username} !")
            next_url = request.GET.get('next', '')
            # N'accepter que les redirections internes (protection contre l'open redirect)
            if not url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            ):
                next_url = 'spots:home'
            return redirect(next_url)
    else:
        form = ConnexionForm()

    return render(request, 'users/login.html', {'form': form})

def user_logout(request):
    logout(request)
    messages.info(request, "Vous avez été déconnecté avec succès.")
    return redirect('spots:home')

@login_required
def profile_view(request):
    """Passeport de découverte & gestion du compte"""
    user = request.user
    preference, _ = Preference.objects.get_or_create(user=user)
    p_form = ProfilUpdateForm(instance=user)
    pref_form = PreferenceForm(instance=preference)

    if request.method == 'POST':
        if 'update_profil' in request.POST:
            p_form = ProfilUpdateForm(
                request.POST, request.FILES,
                # Instance distincte : une saisie invalide ne doit pas altérer request.user à l'affichage
                instance=Utilisateur.objects.get(pk=user.pk),
            )
            if p_form.is_valid():
                p_form.save()
                if p_form.changed_data:
                    journaliser('PROFIL', user=user, description=f"Champs modifiés : {', '.join(p_form.changed_data)}")
                messages.success(request, "Votre profil et photo ont été mis à jour.")
                if p_form.adresse_changee and p_form.instance.email:
                    envoye, erreur = envoyer_verification(request, p_form.instance)
                    if not envoye:
                        messages.warning(request, erreur)
                    return redirect('users:verification_attente')
                return redirect('users:profil')
        elif 'update_pref' in request.POST:
            pref_form = PreferenceForm(request.POST, instance=preference)
            if pref_form.is_valid():
                pref_form.save()
                if pref_form.changed_data:
                    journaliser('PREFERENCES', user=user, description=f"Champs modifiés : {', '.join(pref_form.changed_data)}")
                messages.success(request, "Vos préférences de sortie ont été enregistrées.")
                return redirect('users:profil')
        messages.error(request, "Modification non enregistrée. Veuillez corriger les erreurs indiquées ci-dessous.")

    all_badges = Badge.objects.all()
    user_badges_ids = set(user.badges.values_list('badge_id', flat=True))

    # Check for unlocking new badges
    for b in all_badges:
        if b.id not in user_badges_ids and user.points >= b.points_requis:
            UserBadge.objects.create(user=user, badge=b)
            user_badges_ids.add(b.id)
            Notification.objects.create(
                user=user,
                titre=f"Nouveau Badge Débloqué : {b.nom} !",
                message=f"Félicitations, vous avez débloqué le badge '{b.nom}' ({b.points_requis} pts).",
                lien="/users/profil/"
            )

    return render(request, 'users/profile.html', {
        'user': user,
        'p_form': p_form,
        'pref_form': pref_form,
        'all_badges': all_badges,
        'user_badges_ids': user_badges_ids,
        'points_needed_for_next': max(0, 250 - user.points) if user.points < 250 else max(0, 500 - user.points),
    })

@login_required
def notifications_view(request):
    notifs = Notification.objects.filter(user=request.user).order_by('-date_envoi')
    # Mark all as read
    notifs.filter(est_lue=False).update(est_lue=True)
    return render(request, 'users/notifications.html', {'notifications': notifs})


@login_required
def securite_view(request):
    """Sessions ouvertes et historique d'activité de l'utilisateur connecté (N1)"""
    historique = request.user.journal.exclude(action__in=JournalActivite.ACTIONS_INTERNES)
    return render(request, 'users/securite.html', {
        'sessions': sessions_actives(request.user),
        'session_courante': request.session.session_key,
        'page_obj': Paginator(historique, 15).get_page(request.GET.get('page')),
    })


@login_required
@require_POST
def fermer_sessions_view(request, fiche_id=None):
    """Ferme une autre session de l'utilisateur, ou toutes les autres"""
    nombre = fermer_sessions(request.user, sauf=request.session.session_key, fiche_id=fiche_id)
    if nombre:
        journaliser('SESSIONS', user=request.user, description=f"{nombre} session(s) fermée(s)")
        messages.success(request, f"{nombre} autre(s) session(s) déconnectée(s).")
    else:
        messages.info(request, "Aucune autre session à déconnecter.")
    return redirect('users:securite')


@login_required
def recommandations_view(request):
    """Profil de goûts en langage naturel et recommandations personnalisées (A2)"""
    from . import ia_gouts

    preference, _ = Preference.objects.get_or_create(user=request.user)
    form = GoutsForm(request.POST or None, instance=preference)
    if request.method == 'POST' and form.is_valid():
        try:
            preference.profil_ia = ia_gouts.analyser_texte(form.cleaned_data['description_libre'])
        except ia_gouts.IAIndisponible:
            messages.error(request, "L'analyse IA est momentanément indisponible. Vos goûts n'ont pas été modifiés.")
            return redirect('users:recommandations')
        preference.date_analyse = timezone.now()
        form.save()
        journaliser('PREFERENCES', user=request.user, description="Profil de goûts analysé par l'IA")
        messages.success(request, "Vos goûts ont été analysés.")
        return redirect('users:recommandations')

    try:
        resultat = ia_gouts.recommander(request.user, limite=9)
    except ia_gouts.IAIndisponible:
        resultat = None
    return render(request, 'users/recommandations.html', {
        'form': form,
        'preference': preference,
        'profil': ia_gouts.profil_lisible(preference.profil_ia),
        'resultat': resultat,
    })


@login_required
@require_POST
def retirer_gout_view(request):
    """Corrige le profil de goûts : l'utilisateur retire un critère mal compris par l'IA"""
    preference = get_object_or_404(Preference, user=request.user)
    code = request.POST.get('code')
    for liste in ('aime', 'evite'):
        preference.profil_ia.get(liste, {}).pop(code, None)
    preference.save(update_fields=['profil_ia'])
    return redirect('users:recommandations')
