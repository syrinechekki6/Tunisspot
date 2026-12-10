"""Back-office : gestion des utilisateurs (N1 à N4 et A1). Les URL restent sous « dashboard: »."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from spots.permissions import is_admin

from . import cycle_vie, exports
from .forms import ActionCompteForm
from .journal import journaliser, sessions_actives
from .models import EvaluationRisque, JournalActivite, Utilisateur
from .permissions import (
    EXPORTER, JOURNAL, PERMISSIONS_DELEGABLES, RISQUE, SUSPENDRE, a_permission, peut_agir_sur, permission_requise,
)
from .recherche import filtrer_utilisateurs, statistiques

TAILLES_PAGE = (10, 25, 50)


def _droits(user):
    return {
        'est_admin': is_admin(user),
        'peut_suspendre': a_permission(user, SUSPENDRE),
        'peut_exporter': a_permission(user, EXPORTER),
        'voit_risque': a_permission(user, RISQUE),
        'voit_journal': a_permission(user, JOURNAL),
    }


def _roles_attribuables(user):
    """Seul un super-utilisateur peut nommer un administrateur."""
    return [r for r in Utilisateur.ROLE_CHOICES if user.is_superuser or r[0] != 'ADMIN']


def _retour_liste(request):
    """Retour à la liste en conservant les filtres ; l'URL de base est fixe, seuls les paramètres varient."""
    parametres = QueryDict(request.POST.get('retour', '')).urlencode()
    url = reverse('dashboard:admin_users')
    return redirect(f'{url}?{parametres}' if parametres else url)


@permission_requise()
def admin_users(request):
    """Liste des utilisateurs : recherche, filtres combinés, tri et pagination"""
    users_qs, form, _ = filtrer_utilisateurs(request.GET, request.user)
    taille = request.GET.get('par', '')
    taille = int(taille) if taille in map(str, TAILLES_PAGE) else TAILLES_PAGE[0]
    page = Paginator(users_qs, taille).get_page(request.GET.get('page'))
    for u in page:
        u.gerable = peut_agir_sur(request.user, u)
    return render(request, 'dashboard/admin_users.html', {
        'users_list': page,
        'page_obj': page,
        'total_count': page.paginator.count,
        'form': form,
        'taille': taille,
        'tailles': TAILLES_PAGE,
        'filtres_actifs': any(v for k, v in request.GET.items() if k not in ('page', 'par')),
        'roles_attribuables': _roles_attribuables(request.user),
        'derniere_analyse': EvaluationRisque.objects.order_by('-date_calcul').first(),
        **_droits(request.user),
    })


@permission_requise()
def admin_user_detail(request, user_id):
    """Fiche complète d'un utilisateur"""
    cycle_vie.lever_suspensions_expirees()
    cible = get_object_or_404(Utilisateur.objects.select_related('evaluation_risque'), pk=user_id)
    droits = _droits(request.user)
    contexte = {
        'cible': cible,
        'gerable': peut_agir_sur(request.user, cible),
        'statistiques': statistiques(cible),
        'roles_attribuables': _roles_attribuables(request.user),
        'risque': getattr(cible, 'evaluation_risque', None) if droits['voit_risque'] else None,
        **droits,
    }
    if droits['voit_journal']:
        journal = JournalActivite.objects.filter(Q(user=cible) | Q(acteur=cible)).select_related('acteur')
        contexte['page_obj'] = Paginator(journal, 15).get_page(request.GET.get('page'))
        contexte['nb_sessions'] = sessions_actives(cible).count()
    if droits['est_admin'] and cible.role == 'MODERATEUR':
        accordees = set(cible.user_permissions.values_list('codename', flat=True))
        contexte['permissions_delegables'] = [
            (code, nom, code in accordees) for code, nom in Utilisateur._meta.permissions if code in PERMISSIONS_DELEGABLES
        ]
    return render(request, 'dashboard/admin_user_detail.html', contexte)


def _appliquer(acteur, cible, donnees):
    action = donnees['action']
    if action == 'suspendre':
        cycle_vie.suspendre(cible, acteur, donnees['motif'], donnees['fin'])
    elif action == 'reactiver':
        cycle_vie.reactiver(cible, acteur)
    elif action == 'archiver':
        cycle_vie.archiver(cible, acteur)
    else:
        cycle_vie.changer_role(cible, acteur, donnees['role'])


@permission_requise()
@require_POST
def admin_user_action(request, user_id):
    """Suspendre, réactiver, archiver un compte ou changer son rôle (droits vérifiés dans cycle_vie)"""
    cible = get_object_or_404(Utilisateur, pk=user_id)
    form = ActionCompteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Action non effectuée : données invalides (vérifiez le motif et la date de fin).")
    else:
        try:
            _appliquer(request.user, cible, form.cleaned_data)
            messages.success(request, f"{dict(form.ACTIONS)[form.cleaned_data['action']]} : action effectuée sur {cible.username}.")
        except cycle_vie.ActionInterdite as erreur:
            messages.error(request, f"Action refusée : {erreur}.")
    return redirect('dashboard:admin_user_detail', user_id=user_id)


@permission_requise()
@require_POST
def admin_users_groupe(request):
    """Action groupée ; chaque compte est vérifié individuellement"""
    form = ActionCompteForm(request.POST)
    ids = {int(i) for i in request.POST.getlist('ids') if i.isascii() and i.isdigit() and len(i) < 10}
    if not ids:
        messages.error(request, "Sélectionnez au moins un compte.")
    elif not form.is_valid():
        messages.error(request, "Action non effectuée : choisissez une action et vérifiez la date de fin.")
    else:
        reussis, refus = 0, []
        for cible in Utilisateur.objects.filter(pk__in=ids):
            try:
                _appliquer(request.user, cible, form.cleaned_data)
                reussis += 1
            except cycle_vie.ActionInterdite as erreur:
                refus.append(f"{cible.username} ({erreur})")
        if reussis:
            messages.success(request, f"{dict(form.ACTIONS)[form.cleaned_data['action']]} : {reussis} compte(s) traité(s).")
        if refus:
            messages.warning(request, "Comptes ignorés : " + ' ; '.join(refus[:10]) + (' ; …' if len(refus) > 10 else ''))
    return _retour_liste(request)


@permission_requise('admin')
@require_POST
def admin_user_permissions(request, user_id):
    """Permissions déléguées à un modérateur"""
    cible = get_object_or_404(Utilisateur, pk=user_id)
    try:
        cycle_vie.definir_permissions(cible, request.user, request.POST.getlist('permissions'))
        messages.success(request, f"Permissions de {cible.username} mises à jour.")
    except cycle_vie.ActionInterdite as erreur:
        messages.error(request, f"Action refusée : {erreur}.")
    return redirect('dashboard:admin_user_detail', user_id=user_id)


@permission_requise('admin')
def admin_user_delete(request, user_id):
    """Suppression définitive, réservée aux comptes déjà archivés"""
    cible = get_object_or_404(Utilisateur, pk=user_id)
    if not peut_agir_sur(request.user, cible):
        messages.error(request, "Action interdite : ce compte est protégé (votre propre compte ou niveau hiérarchique).")
        return redirect('dashboard:admin_users')
    if cible.statut_compte != 'ARCHIVE':
        messages.error(request, "Archivez d'abord ce compte : la suppression définitive ne concerne que les comptes archivés.")
        return redirect('dashboard:admin_user_detail', user_id=user_id)
    if request.method == 'POST':
        identifiant = cible.username
        cycle_vie.supprimer_definitivement(cible, request.user)
        messages.success(request, f"Le compte utilisateur '{identifiant}' a été supprimé définitivement de la base de données.")
        return redirect('dashboard:admin_users')
    return render(request, 'dashboard/user_confirm_delete.html', {'user_to_delete': cible})


@permission_requise(JOURNAL)
def admin_journal(request):
    """Journal d'activité global avec filtres"""
    journal = JournalActivite.objects.select_related('user', 'acteur')
    q, action = request.GET.get('q', '').strip()[:100], request.GET.get('action', '')
    if q:
        journal = journal.filter(
            Q(identifiant__icontains=q) | Q(description__icontains=q) | Q(acteur__username__icontains=q)
            | Q(adresse_ip__icontains=q)
        )
    if action in dict(JournalActivite.ACTION_CHOICES):
        journal = journal.filter(action=action)
    return render(request, 'dashboard/admin_journal.html', {
        'page_obj': Paginator(journal, 25).get_page(request.GET.get('page')),
        'q': q, 'action': action, 'actions': JournalActivite.ACTION_CHOICES,
    })


@permission_requise(RISQUE)
@require_POST
def admin_risques_calculer(request):
    """Lance le détecteur de comptes suspects sur la population réelle"""
    from . import ia_risque
    try:
        resultat = ia_risque.evaluer_population()
    except ia_risque.AnalyseImpossible as erreur:
        messages.error(request, f"Analyse impossible : {erreur}")
    else:
        journaliser('ANALYSE_RISQUE', description=f"{resultat['total']} comptes analysés, {resultat['eleves']} à risque élevé")
        messages.success(request, f"{resultat['total']} comptes analysés, {resultat['eleves']} à risque élevé.")
        if resultat['indicatif']:
            messages.warning(request, f"Résultat indicatif : {resultat['total']} comptes ne suffisent pas pour un modèle fiable.")
    user_id = request.POST.get('user_id', '')
    if user_id and Utilisateur.objects.filter(pk__in=[user_id] if user_id.isascii() and user_id.isdigit() else []).exists():
        return redirect('dashboard:admin_user_detail', user_id=int(user_id))
    return _retour_liste(request)


def _reponse_pdf(contenu, nom):
    reponse = HttpResponse(contenu, content_type='application/pdf')
    reponse['Content-Disposition'] = f'attachment; filename="{nom}_{timezone.localtime():%Y%m%d_%H%M}.pdf"'
    reponse['Cache-Control'] = 'no-store'
    return reponse


@permission_requise(EXPORTER)
def admin_users_pdf(request):
    """Export PDF de tous les utilisateurs correspondant aux filtres courants"""
    users_qs, _, criteres = filtrer_utilisateurs(request.GET, request.user)
    users = list(users_qs)
    contenu = exports.liste_pdf(users, criteres, request.user, a_permission(request.user, RISQUE))
    journaliser('EXPORT_PDF', description=f"Liste de {len(users)} utilisateur(s) - " + ', '.join(f'{k} : {v}' for k, v in criteres))
    return _reponse_pdf(contenu, 'utilisateurs')


@permission_requise(EXPORTER)
def admin_user_pdf(request, user_id):
    """Export PDF de la fiche d'un utilisateur"""
    cycle_vie.lever_suspensions_expirees()
    cible = get_object_or_404(Utilisateur, pk=user_id)
    contenu = exports.fiche_pdf(
        cible, request.user,
        voit_risque=a_permission(request.user, RISQUE), voit_journal=a_permission(request.user, JOURNAL),
    )
    journaliser('EXPORT_PDF', user=cible, description=f"Fiche de {cible.username}")
    return _reponse_pdf(contenu, f'utilisateur_{cible.pk}')
