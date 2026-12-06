from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.db.models import Sum, Count, Avg
from django.views.decorators.http import require_POST
from spots.models import Lieu, Avis, Photo, Revendication, Signalement, Categorie
from spots.services import (
    compute_lieu_completeness,
    get_avis_photos_menu_stats,
    get_catalogue_stats,
    suggest_dynamic_crowd_level,
)
from users.journal import journaliser
from users.models import Utilisateur, Notification
from events.models import StatistiqueFiche, OffrePromotion

def is_admin_or_moderator(user):
    return user.is_authenticated and (user.is_staff or user.role in ['ADMIN', 'MODERATEUR'])

@login_required
@user_passes_test(is_admin_or_moderator)
def admin_dashboard(request):
    """Back-office Administrateur & Modération (RF30)"""
    total_spots = Lieu.objects.count()
    total_users = Utilisateur.objects.count()
    total_avis = Avis.objects.count()
    signalements_en_attente = Signalement.objects.filter(statut='NOUVEAU').count()
    revendications_en_attente = Revendication.objects.filter(statut='EN_ATTENTE').count()

    avis_en_attente = Avis.objects.filter(statut_moderation='EN_ATTENTE')
    photos_en_attente = Photo.objects.filter(statut_moderation='EN_ATTENTE').select_related('lieu', 'user').order_by('-date_ajout')
    lieux_en_attente = Lieu.objects.filter(statut='EN_ATTENTE').order_by('-date_creation')
    lieux_en_attente_count = lieux_en_attente.count()
    signalements = Signalement.objects.all().order_by('-date_signalement')[:10]
    revendications = Revendication.objects.filter(statut='EN_ATTENTE').order_by('-date_demande')
    recents_lieux = Lieu.objects.filter(statut='ACTIF').order_by('-date_creation')[:6]
    catalogue_stats = get_catalogue_stats()

    return render(request, 'dashboard/admin_dashboard.html', {
        'total_spots': total_spots,
        'total_users': total_users,
        'total_avis': total_avis,
        'signalements_en_attente': signalements_en_attente,
        'revendications_en_attente': revendications_en_attente,
        'lieux_en_attente': lieux_en_attente,
        'lieux_en_attente_count': lieux_en_attente_count,
        'avis_en_attente': avis_en_attente,
        'photos_en_attente': photos_en_attente,
        'signalements': signalements,
        'revendications': revendications,
        'recents_lieux': recents_lieux,
        'catalogue_stats': catalogue_stats,
    })

# VALIDATION DES LIEUX PAR L'ADMINISTRATEUR (WORKFLOW VISITEUR -> ADMIN)
@login_required
@user_passes_test(is_admin_or_moderator)
@require_POST
def admin_valider_lieu(request, lieu_id, action):
    """
    Workflow validation de lieu :
    - accepter : devient public (statut='ACTIF'), notifie l'auteur et crédite 30 pts
    - refuser : supprime automatiquement le lieu et notifie l'auteur
    """
    lieu = get_object_or_404(Lieu, pk=lieu_id)
    if lieu.statut != 'EN_ATTENTE':
        messages.info(request, f"Le spot '{lieu.nom}' a déjà été traité.")
        return redirect('dashboard:admin_dashboard')

    if action == 'accepter':
        lieu.statut = 'ACTIF'
        lieu.save()
        if lieu.proprietaire:
            lieu.proprietaire.points += 30
            lieu.proprietaire.save(update_fields=['points'])
            Notification.objects.create(
                user=lieu.proprietaire,
                titre="Spot validé avec succès ! 🎉",
                message=f"Félicitations ! Votre lieu '{lieu.nom}' a été approuvé par l'administrateur et est maintenant public (+30 pts).",
                lien=f"/spot/{lieu.slug}/"
            )
        journaliser('MODERATION', user=lieu.proprietaire, description=f"Lieu accepté : {lieu.nom}")
        messages.success(request, f"Le spot '{lieu.nom}' a été accepté et est désormais public.")
    elif action == 'refuser':
        nom = lieu.nom
        if lieu.proprietaire:
            Notification.objects.create(
                user=lieu.proprietaire,
                titre="Proposition de lieu non retenue",
                message=f"Votre proposition de lieu '{nom}' n'a pas été retenue par l'administration de TunisSpot.",
                lien="/users/profil/"
            )
        journaliser('MODERATION', user=lieu.proprietaire, description=f"Lieu refusé : {nom}")
        lieu.delete()
        messages.warning(request, f"La proposition de lieu '{nom}' a été refusée et supprimée automatiquement.")
    return redirect('dashboard:admin_dashboard')

@login_required
@user_passes_test(is_admin_or_moderator)
@require_POST
def moderer_avis(request, avis_id, action):
    avis = get_object_or_404(Avis, pk=avis_id)
    if action == 'approuver':
        avis.statut_moderation = 'APPROUVE'
        messages.success(request, f"L'avis de {avis.user.username} a été approuvé.")
    elif action == 'rejeter':
        avis.statut_moderation = 'REJETE'
        messages.warning(request, f"L'avis de {avis.user.username} a été rejeté.")
    avis.save()
    journaliser('MODERATION', user=avis.user, description=f"Avis sur {avis.lieu.nom} : {avis.get_statut_moderation_display()}")
    avis.lieu.calculer_note_moyenne()
    return redirect('dashboard:admin_dashboard')

@login_required
@user_passes_test(is_admin_or_moderator)
@require_POST
def moderer_photo(request, photo_id, action):
    photo = get_object_or_404(Photo, pk=photo_id)
    if action == 'approuver':
        photo.approuver()
        messages.success(request, f"La photo #{photo.id} pour {photo.lieu.nom} a été approuvée.")
    elif action == 'rejeter':
        photo.rejeter()
        messages.warning(request, f"La photo #{photo.id} pour {photo.lieu.nom} a été rejetée.")
    journaliser('MODERATION', user=photo.user, description=f"Photo de {photo.lieu.nom} : {photo.get_statut_moderation_display()}")
    return redirect('dashboard:admin_dashboard')


@login_required
@user_passes_test(is_admin_or_moderator)
@require_POST
def traiter_revendication(request, rev_id, action):
    rev = get_object_or_404(Revendication, pk=rev_id)
    if action == 'valider':
        rev.statut = 'APPROUVEE'
        rev.lieu.proprietaire = rev.user
        rev.lieu.save(update_fields=['proprietaire'])

        # Passer l'utilisateur en rôle propriétaire si besoin
        if getattr(rev.user, 'role', '') not in ('ADMIN', 'MODERATEUR'):
            if rev.user.role != 'PROPRIETAIRE':
                journaliser('ROLE', user=rev.user, description=f"{rev.user.get_role_display()} → Propriétaire (revendication validée)")
            rev.user.role = 'PROPRIETAIRE'
            rev.user.save(update_fields=['role'])

        # Rejeter automatiquement les autres demandes concurrentes en attente pour ce même lieu
        concurrentes = Revendication.objects.filter(
            lieu=rev.lieu,
            statut='EN_ATTENTE',
        ).exclude(pk=rev.pk).select_related('user')
        for autre in concurrentes:
            autre.statut = 'REJETEE'
            autre.save(update_fields=['statut'])
            Notification.objects.create(
                user=autre.user,
                titre=f"Revendication clôturée — {rev.lieu.nom}",
                message=f"La fiche {rev.lieu.nom} a été attribuée à un autre gestionnaire vérifié.",
                lien=f"/spot/{rev.lieu.slug}/",
            )

        Notification.objects.create(
            user=rev.user,
            titre="Revendication approuvée !",
            message=f"Félicitations, vous êtes désormais le gestionnaire officiel de la fiche {rev.lieu.nom}.",
            lien=f"/spot/{rev.lieu.slug}/"
        )
        messages.success(request, f"La revendication pour {rev.lieu.nom} a été validée. {rev.user.username} est maintenant propriétaire.")
    elif action == 'rejeter':
        rev.statut = 'REJETEE'
        Notification.objects.create(
            user=rev.user,
            titre=f"Revendication non retenue — {rev.lieu.nom}",
            message=f"Votre demande de revendication pour {rev.lieu.nom} n'a pas été retenue.",
            lien=f"/spot/{rev.lieu.slug}/",
        )
        messages.info(request, "La demande de revendication a été rejetée.")
    rev.save()
    journaliser('MODERATION', user=rev.user, description=f"Revendication de {rev.lieu.nom} : {rev.get_statut_display()}")
    return redirect('dashboard:admin_dashboard')

@login_required
def owner_dashboard(request):
    """Tableau de bord Propriétaire d'Établissement (Module 6)"""
    mes_lieux = list(Lieu.objects.filter(proprietaire=request.user))
    if not mes_lieux and not request.user.is_staff:
        # Check if user has pending claims
        pending_claim = Revendication.objects.filter(user=request.user, statut='EN_ATTENTE').first()
        return render(request, 'dashboard/owner_dashboard.html', {
            'aucun_lieu': True,
            'pending_claim': pending_claim
        })

    # Stats aggregations
    stats = StatistiqueFiche.objects.filter(lieu__in=mes_lieux)
    total_vues = stats.aggregate(Sum('nombre_vues'))['nombre_vues__sum'] or 0
    total_itineraires = stats.aggregate(Sum('nombre_clics_itineraire'))['nombre_clics_itineraire__sum'] or 0
    total_favoris = stats.aggregate(Sum('nombre_ajouts_favoris'))['nombre_ajouts_favoris__sum'] or 0
    total_menus = stats.aggregate(Sum('nombre_clics_menu'))['nombre_clics_menu__sum'] or 0

    for spot in mes_lieux:
        spot.completude = compute_lieu_completeness(spot)
        spot.stats_detail = get_avis_photos_menu_stats(spot)
        spot.affluence_suggeree = suggest_dynamic_crowd_level(spot)

    return render(request, 'dashboard/owner_dashboard.html', {
        'mes_lieux': mes_lieux,
        'mes_lieux_count': len(mes_lieux),
        'total_vues': total_vues,
        'total_itineraires': total_itineraires,
        'total_favoris': total_favoris,
        'total_menus': total_menus,
        'aucun_lieu': False
    })
