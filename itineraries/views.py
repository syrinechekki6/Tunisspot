import random
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from events.models import Evenement
from users.permissions import email_verifie_requis
from django.contrib import messages
from django.utils import timezone
from spots.models import Categorie, Lieu
from transports.views import calculate_distance
from users.models import Notification
from .models import Itineraire, Etape, ListeFavoris, SortieGroupe, PropositionLieu, Vote
from .forms import ItineraireForm, EtapeForm, ListeFavorisForm, SortieGroupeForm
from .services_ia import (
    appliquer_correction_ia,
    diagnostiquer_itineraire,
    generer_itineraire_rag,
    optimiser_itineraire_tsptw,
)
from .services_export import (
    generer_ics_itineraire,
    generer_pdf_itineraire,
    generer_pdf_liste_itineraires,
)


def _is_owner_or_admin(user, owner):
    return user.is_authenticated and (
        user == owner or user.is_staff or getattr(user, 'role', '') == 'ADMIN'
    )


def _is_admin(user):
    return user.is_authenticated and (user.is_staff or getattr(user, 'role', '') == 'ADMIN')


def _recalculer_itineraire(itineraire):
    """Réindexe les étapes, met à jour distances/trajets et la durée totale."""
    etapes = list(itineraire.etapes.select_related('lieu').order_by('ordre', 'id'))
    vitesses = {'PIED': 4.5, 'TGM': 28.0, 'TAXI': 35.0, 'VOITURE': 38.0}
    total_minutes = 0
    prev_lieu = None
    for idx, etape in enumerate(etapes, start=1):
        changed = []
        if etape.ordre != idx:
            etape.ordre = idx
            changed.append('ordre')
        if prev_lieu is None:
            if etape.distance != 0.0:
                etape.distance = 0.0
                changed.append('distance')
            if etape.duree_trajet != 0:
                etape.duree_trajet = 0
                changed.append('duree_trajet')
        else:
            dist = calculate_distance(
                prev_lieu.latitude, prev_lieu.longitude,
                etape.lieu.latitude, etape.lieu.longitude,
            )
            vitesse = vitesses.get(etape.mode_transport, 20.0)
            duree = max(2, int((dist / vitesse) * 60))
            if etape.distance != dist:
                etape.distance = dist
                changed.append('distance')
            if etape.duree_trajet != duree:
                etape.duree_trajet = duree
                changed.append('duree_trajet')
        if changed:
            etape.save(update_fields=changed)
        total_minutes += (etape.duree_visite or 0) + (etape.duree_trajet or 0)
        prev_lieu = etape.lieu

    if etapes and itineraire.duree_totale != total_minutes:
        itineraire.duree_totale = total_minutes
        itineraire.save(update_fields=['duree_totale'])


def _filtrer_trier_itineraires(request, queryset):
    """Filtre, recherche et trie un queryset d'itinéraires (N4)."""
    qs = queryset.select_related('user').annotate(nb_etapes=Count('etapes', distinct=True))

    q = (request.GET.get('q') or '').strip()
    date_min = (request.GET.get('date_min') or '').strip()
    date_max = (request.GET.get('date_max') or '').strip()
    budget_min = (request.GET.get('budget_min') or '').strip()
    budget_max = (request.GET.get('budget_max') or '').strip()
    duree_min = (request.GET.get('duree_min') or '').strip()
    duree_max = (request.GET.get('duree_max') or '').strip()
    mode = (request.GET.get('mode') or '').strip()
    statut = (request.GET.get('statut') or '').strip()
    min_etapes = (request.GET.get('min_etapes') or '').strip()
    categorie = (request.GET.get('categorie') or '').strip()
    sort = (request.GET.get('sort') or '-creation').strip()

    if q:
        qs = qs.filter(
            Q(titre__icontains=q)
            | Q(description__icontains=q)
            | Q(user__username__icontains=q)
            | Q(user__nom__icontains=q)
            | Q(etapes__lieu__nom__icontains=q)
            | Q(etapes__lieu__quartier__nom__icontains=q)
        ).distinct()
    if date_min:
        qs = qs.filter(date__gte=date_min)
    if date_max:
        qs = qs.filter(date__lte=date_max)
    if budget_min:
        try:
            qs = qs.filter(budget__gte=float(budget_min))
        except ValueError:
            pass
    if budget_max:
        try:
            qs = qs.filter(budget__lte=float(budget_max))
        except ValueError:
            pass
    if duree_min:
        try:
            qs = qs.filter(duree_totale__gte=int(duree_min))
        except ValueError:
            pass
    if duree_max:
        try:
            qs = qs.filter(duree_totale__lte=int(duree_max))
        except ValueError:
            pass
    if mode:
        qs = qs.filter(mode_transport=mode)
    if statut:
        qs = qs.filter(statut=statut)
    if min_etapes:
        try:
            qs = qs.filter(nb_etapes__gte=int(min_etapes))
        except ValueError:
            pass
    if categorie:
        qs = qs.filter(etapes__lieu__categorie__slug=categorie).distinct()

    sort_map = {
        'date': 'date',
        '-date': '-date',
        'budget': 'budget',
        '-budget': '-budget',
        'duree': 'duree_totale',
        '-duree': '-duree_totale',
        'etapes': 'nb_etapes',
        '-etapes': '-nb_etapes',
        'creation': 'date_creation',
        '-creation': '-date_creation',
    }
    if sort in ('risque', '-risque'):
        items = list(qs)
        items.sort(
            key=lambda it: diagnostiquer_itineraire(it)['score_risque'],
            reverse=(sort == '-risque'),
        )
        return items, {
            'q': q, 'date_min': date_min, 'date_max': date_max,
            'budget_min': budget_min, 'budget_max': budget_max,
            'duree_min': duree_min, 'duree_max': duree_max,
            'mode': mode, 'statut': statut, 'min_etapes': min_etapes,
            'categorie': categorie, 'sort': sort,
        }

    qs = qs.order_by(sort_map.get(sort, '-date_creation'))
    return qs, {
        'q': q, 'date_min': date_min, 'date_max': date_max,
        'budget_min': budget_min, 'budget_max': budget_max,
        'duree_min': duree_min, 'duree_max': duree_max,
        'mode': mode, 'statut': statut, 'min_etapes': min_etapes,
        'categorie': categorie, 'sort': sort,
    }


def itinerary_list(request):
    base_qs = Itineraire.objects.filter(est_public=True).exclude(statut='ARCHIVE')
    filtered, filtres = _filtrer_trier_itineraires(request, base_qs)
    paginator = Paginator(filtered, 9)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'itineraries/itinerary_list.html', {
        'itineraires': page_obj,
        'page_obj': page_obj,
        'filtres': filtres,
        'categories': Categorie.objects.all(),
        'modes': Itineraire.MODE_TRANSPORT_CHOICES,
        'statuts': Itineraire.STATUT_CHOICES,
        'is_admin_view': False,
    })


def itinerary_detail(request, lien_partage):
    itineraire = get_object_or_404(Itineraire, lien_partage=lien_partage)
    if not itineraire.est_public and not _is_owner_or_admin(request.user, itineraire.user):
        messages.error(request, "Cet itinéraire est privé.")
        return redirect('itineraries:itinerary_list')
    etapes = itineraire.etapes.select_related('lieu', 'lieu__categorie', 'lieu__quartier', 'evenement').order_by('ordre')
    diag = diagnostiquer_itineraire(itineraire)
    return render(request, 'itineraries/itinerary_detail.html', {
        'itineraire': itineraire,
        'etapes': etapes,
        'can_edit': _is_owner_or_admin(request.user, itineraire.user),
        'diag': diag,
    })

def nom_quartier(lieu):
    """Le quartier d'un lieu est facultatif."""
    return lieu.quartier.nom if lieu.quartier else 'Grand Tunis'

def generator(request):
    """FONCTION UNIQUE : « Générateur de Journée Parfaite » (RF16) + Assistant RAG IA-3 (RF26/RF28)"""
    programme_genere = None
    rag_result = None
    prompt_ia = (request.GET.get('prompt_ia') or '').strip()
    duree_choisie = request.GET.get('duree', 'JOURNEE')
    budget_choisi = request.GET.get('budget', 'MOYEN')
    ambiance_choisie = request.GET.get('ambiance', 'ROMANTIQUE')

    if prompt_ia:
        rag_result = generer_itineraire_rag(prompt_ia, user=request.user)
        if not rag_result:
            messages.info(request, "Aucun lieu actif disponible pour générer un itinéraire.")

    spots_pool = []
    if request.GET.get('generate') == '1':
        spots_pool = list(Lieu.objects.filter(statut='ACTIF').select_related('categorie', 'quartier'))
        if not spots_pool:
            messages.info(request, "Aucun lieu n'est encore publié : impossible de générer un programme.")

    if spots_pool:
        # Filtrage selon le budget choisi (RF16)
        if budget_choisi == 'ECO':
            budget_pool = [s for s in spots_pool if s.fourchette_prix == '€' or s.prix_moyen <= 25]
        elif budget_choisi == 'PREMIUM':
            budget_pool = [s for s in spots_pool if s.fourchette_prix in ['€€', '€€€'] or s.prix_moyen >= 35]
        else:
            budget_pool = [s for s in spots_pool if s.prix_moyen <= 60]

        if len(budget_pool) >= 3:
            spots_pool = budget_pool

        if ambiance_choisie == 'ROMANTIQUE':
            candidats = [s for s in spots_pool if s.ambiance_romantique or s.vue_mer or nom_quartier(s) in ['Sidi Bou Saïd', 'Gammarth', 'La Marsa']]
        elif ambiance_choisie == 'CULTURE':
            candidats = [s for s in spots_pool if s.categorie.slug in ['culture'] or nom_quartier(s) in ['Médina de Tunis', 'Carthage']]
        elif ambiance_choisie == 'DETENTE':
            candidats = [s for s in spots_pool if s.vue_mer or s.terrasse or nom_quartier(s) in ['La Marsa', 'Sidi Bou Saïd']]
        else:
            candidats = [s for s in spots_pool if s.categorie.slug in ['restaurants', 'cafes']]

        if len(candidats) < 3:
            candidats = spots_pool

        cafes = [s for s in candidats if s.categorie.slug == 'cafes'] or spots_pool
        restos = [s for s in candidats if s.categorie.slug == 'restaurants'] or spots_pool
        autres = [s for s in candidats if s.categorie.slug in ['culture', 'rooftops', 'activites']] or spots_pool

        etape1 = random.choice(cafes)
        etape2 = random.choice([s for s in outros if s != etape1] if (outros := [s for s in autres if s != etape1]) else restos)
        etape3 = random.choice([s for s in restos if s not in [etape1, etape2]] or spots_pool)

        programme_genere = [
            {'ordre': 1, 'moment': '10:00 - Pause Matinale', 'spot': etape1, 'action': 'Dégustation café/thé & douceurs', 'duree': '60 min', 'duree_min': 60, 'heure': '10:00', 'mode': 'PIED', 'transport': 'Départ'},
            {'ordre': 2, 'moment': '12:30 - Découverte & Balade', 'spot': etape2, 'action': 'Visite culturelle ou flânerie panoramique', 'duree': '90 min', 'duree_min': 90, 'heure': '12:30', 'mode': 'TGM', 'transport': 'TGM / 15 min'},
            {'ordre': 3, 'moment': '15:30 - Halte Gourmande', 'spot': etape3, 'action': 'Saveurs tunisiennes au bord de mer ou patio', 'duree': '120 min', 'duree_min': 120, 'heure': '15:30', 'mode': 'PIED', 'transport': 'À pied / 10 min'},
        ]

        if duree_choisie == 'JOURNEE':
            rooftops = [s for s in spots_pool if s.categorie.slug == 'rooftops' or s.vue_mer] or spots_pool
            etape4 = random.choice([s for s in rooftops if s not in [etape1, etape2, etape3]] or spots_pool)
            programme_genere.append(
                {'ordre': 4, 'moment': '18:30 - Coucher de Soleil & Chill', 'spot': etape4, 'action': 'Vue magique sur le golfe de Tunis', 'duree': '90 min', 'duree_min': 90, 'heure': '18:30', 'mode': 'TAXI', 'transport': 'Taxi / 10 min'}
            )

    return render(request, 'itineraries/generator.html', {
        'programme_genere': programme_genere,
        'rag_result': rag_result,
        'prompt_ia': prompt_ia,
        'duree_choisie': duree_choisie,
        'budget_choisi': budget_choisi,
        'ambiance_choisie': ambiance_choisie,
    })


@login_required
@email_verifie_requis
@require_POST
def generator_save(request):
    """Enregistre en base le programme généré par le Générateur (RF16/RF17)."""
    spot_ids = request.POST.getlist('spot_ids')
    if not spot_ids:
        messages.error(request, "Aucun programme à enregistrer.")
        return redirect('itineraries:generator')

    ambiance = request.POST.get('ambiance', 'Sur-mesure')
    budget_code = request.POST.get('budget', 'MOYEN')
    budget_map = {'ECO': 25.0, 'MOYEN': 55.0, 'PREMIUM': 110.0}
    try:
        budget_val = float(request.POST.get('budget_dt')) if request.POST.get('budget_dt') else budget_map.get(budget_code, 55.0)
    except (TypeError, ValueError):
        budget_val = budget_map.get(budget_code, 55.0)
    titre_custom = (request.POST.get('titre') or '').strip()
    heures = ['10:00', '12:30', '15:30', '18:30']
    durees = [60, 90, 120, 90]
    modes = ['PIED', 'TGM', 'PIED', 'TAXI']

    itin = Itineraire.objects.create(
        user=request.user,
        titre=titre_custom or f"Journée {ambiance.title()} à Tunis",
        description=f"Itinéraire généré automatiquement ({ambiance.lower()}).",
        budget=budget_val,
        mode_transport='MIXTE',
        est_public=True,
    )
    for idx, sid in enumerate(spot_ids):
        spot = Lieu.objects.filter(pk=sid, statut='ACTIF').first()
        if not spot:
            continue
        Etape.objects.create(
            itineraire=itin,
            lieu=spot,
            ordre=idx + 1,
            heure_arrivee=heures[idx] if idx < len(heures) else None,
            duree_visite=durees[idx] if idx < len(durees) else 60,
            mode_transport=modes[idx] if idx < len(modes) else 'PIED',
        )

    _recalculer_itineraire(itin)
    request.user.points += 25
    request.user.save(update_fields=['points'])
    messages.success(request, f"Votre journée générée '{itin.titre}' a été enregistrée ! (+25 points)")
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)

# CRUD ITINÉRAIRES (Ajouter, Modifier, Supprimer)
@login_required
@email_verifie_requis
def itinerary_create(request):
    if request.method == 'POST':
        form = ItineraireForm(request.POST)
        if form.is_valid():
            itin = form.save(commit=False)
            itin.user = request.user
            itin.save()

            request.user.points += 25
            request.user.save(update_fields=['points'])

            messages.success(request, f"Votre itinéraire '{itin.titre}' a été créé dans la base de données ! (+25 points)")
            return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)
    else:
        form = ItineraireForm()

    return render(request, 'itineraries/itinerary_form.html', {'form': form, 'title': 'Créer un itinéraire personnalisé'})

@login_required
@email_verifie_requis
def itinerary_edit(request, pk):
    itin = get_object_or_404(Itineraire, pk=pk)
    if itin.user != request.user and not (request.user.is_staff or request.user.role == 'ADMIN'):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_list')

    if request.method == 'POST':
        form = ItineraireForm(request.POST, instance=itin)
        if form.is_valid():
            form.save()
            messages.success(request, f"L'itinéraire '{itin.titre}' a été modifié dans la base de données.")
            return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)
    else:
        form = ItineraireForm(instance=itin)

    return render(request, 'itineraries/itinerary_form.html', {'form': form, 'title': f"Modifier {itin.titre}"})

@login_required
def itinerary_delete(request, pk):
    itin = get_object_or_404(Itineraire, pk=pk)
    if itin.user != request.user and not (request.user.is_staff or request.user.role == 'ADMIN'):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_list')

    if request.method == 'POST':
        titre = itin.titre
        itin.delete()
        messages.success(request, f"L'itinéraire '{titre}' a été supprimé de la base de données.")
        return redirect('itineraries:my_itineraries')

    return render(request, 'itineraries/itinerary_confirm_delete.html', {'itineraire': itin})

@login_required
@email_verifie_requis
def create_with_spot(request, spot_id):
    spot = get_object_or_404(Lieu, pk=spot_id)
    itin = Itineraire.objects.create(
        user=request.user,
        titre=f"Sortie à {spot.nom} et alentours",
        description=f"Itinéraire incluant {spot.nom} ({nom_quartier(spot)}).",
        budget=spot.prix_moyen + 20,
        duree_totale=180
    )
    Etape.objects.create(
        itineraire=itin,
        lieu=spot,
        ordre=1,
        duree_visite=90,
        mode_transport='PIED',
        duree_trajet=0,
        distance=0.0
    )
    messages.success(request, f"'{spot.nom}' a été ajouté comme première étape de votre nouvel itinéraire !")
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)

@login_required
@email_verifie_requis
def etape_add(request, itineraire_id):
    itin = get_object_or_404(Itineraire, pk=itineraire_id)
    if not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_list')

    if request.method == 'POST':
        form = EtapeForm(request.POST)
        if form.is_valid():
            etape = form.save(commit=False)
            etape.itineraire = itin
            etape.save()
            _recalculer_itineraire(itin)
            messages.success(request, f"L'étape {etape.lieu.nom} a été ajoutée !")
            return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)
    else:
        next_order = itin.etapes.count() + 1
        form = EtapeForm(initial={'ordre': next_order})

    return render(request, 'itineraries/etape_form.html', {'form': form, 'itineraire': itin})


@login_required
@require_POST
def etape_move(request, pk, direction):
    etape = get_object_or_404(Etape, pk=pk)
    itin = etape.itineraire
    if not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)

    etapes = list(itin.etapes.order_by('ordre', 'id'))
    idx = next((i for i, e in enumerate(etapes) if e.pk == etape.pk), None)
    if idx is not None:
        if direction == 'up' and idx > 0:
            etapes[idx], etapes[idx - 1] = etapes[idx - 1], etapes[idx]
        elif direction == 'down' and idx < len(etapes) - 1:
            etapes[idx], etapes[idx + 1] = etapes[idx + 1], etapes[idx]
        for new_order, e in enumerate(etapes, start=1):
            if e.ordre != new_order:
                e.ordre = new_order
                e.save(update_fields=['ordre'])
        _recalculer_itineraire(itin)
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)


@login_required
@require_POST
def etape_delete(request, pk):
    etape = get_object_or_404(Etape, pk=pk)
    itin = etape.itineraire
    itin_lien = itin.lien_partage
    if not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_detail', lien_partage=itin_lien)

    nom_lieu = etape.lieu.nom
    etape.delete()
    _recalculer_itineraire(itin)
    messages.success(request, f"L'étape '{nom_lieu}' a été supprimée de l'itinéraire.")
    return redirect('itineraries:itinerary_detail', lien_partage=itin_lien)

@login_required
def my_itineraries(request):
    base_qs = Itineraire.objects.filter(user=request.user)
    filtered, filtres = _filtrer_trier_itineraires(request, base_qs)
    paginator = Paginator(filtered, 9)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'itineraries/itinerary_list.html', {
        'itineraires': page_obj,
        'page_obj': page_obj,
        'filtres': filtres,
        'categories': Categorie.objects.all(),
        'modes': Itineraire.MODE_TRANSPORT_CHOICES,
        'statuts': Itineraire.STATUT_CHOICES,
        'is_my_list': True,
        'is_admin_view': False,
    })

# FAVORIS (RF20)
@login_required
def favoris(request):
    listes = ListeFavoris.objects.filter(user=request.user).prefetch_related('lieux')
    if not listes.exists():
        default_list = ListeFavoris.objects.create(user=request.user, nom="Mes coups de cœur")
        listes = [default_list]
    mes_itineraires = Itineraire.objects.filter(user=request.user).order_by('-date_creation')
    return render(request, 'itineraries/favoris.html', {'listes': listes, 'mes_itineraires': mes_itineraires})

@login_required
def toggle_favorite(request, spot_id):
    spot = get_object_or_404(Lieu, pk=spot_id)
    liste = ListeFavoris.objects.filter(user=request.user, nom="Mes coups de cœur").first()
    if liste is None:
        liste = ListeFavoris.objects.create(user=request.user, nom="Mes coups de cœur")
    if spot in liste.lieux.all():
        liste.lieux.remove(spot)
        messages.info(request, f"'{spot.nom}' retiré de vos favoris.")
    else:
        liste.lieux.add(spot)
        stat, _ = spot.statistiques.get_or_create(date_stat=timezone.now().date())
        stat.nombre_ajouts_favoris += 1
        stat.save(update_fields=['nombre_ajouts_favoris'])
        messages.success(request, f"'{spot.nom}' ajouté à vos favoris ❤️")

    return redirect(request.META.get('HTTP_REFERER', 'spots:home'))

# SORTIES DE GROUPE & VOTES (Module 5)
@login_required
@email_verifie_requis
def group_trips(request):
    sorties = SortieGroupe.objects.filter(createur=request.user).order_by('-date_sortie')
    if request.method == 'POST':
        form = SortieGroupeForm(request.POST)
        if form.is_valid():
            sg = form.save(commit=False)
            sg.createur = request.user
            sg.save()
            messages.success(request, f"Sortie de groupe '{sg.titre}' créée ! Partagez le code {sg.code_invitation} avec vos amis.")
            return redirect('itineraries:group_trip_detail', code=sg.code_invitation)
    else:
        form = SortieGroupeForm()

    return render(request, 'itineraries/group_trips.html', {'sorties': sorties, 'form': form})

@login_required
def group_trip_detail(request, code):
    sortie = get_object_or_404(SortieGroupe, code_invitation=code)
    propositions = sortie.propositions.select_related('lieu', 'propose_par').all()
    lieux_disponibles = Lieu.objects.filter(statut='ACTIF').order_by('nom')

    if request.method == 'POST' and 'propose_lieu' in request.POST:
        lieu_id = request.POST.get('lieu_id')
        comm = request.POST.get('commentaire', '')
        try:
            lieu_pk = int(lieu_id)
        except (TypeError, ValueError):
            messages.error(request, "Veuillez sélectionner un lieu valide.")
            return redirect('itineraries:group_trip_detail', code=code)
        lieu = get_object_or_404(Lieu, pk=lieu_pk)
        PropositionLieu.objects.create(sortie=sortie, lieu=lieu, propose_par=request.user, commentaire=comm)
        messages.success(request, f"'{lieu.nom}' proposé au vote !")
        return redirect('itineraries:group_trip_detail', code=code)

    return render(request, 'itineraries/group_trip_detail.html', {
        'sortie': sortie,
        'propositions': propositions,
        'lieux_disponibles': lieux_disponibles,
    })

@login_required
def vote_proposition(request, prop_id):
    prop = get_object_or_404(PropositionLieu, pk=prop_id)
    vote, created = Vote.objects.get_or_create(proposition=prop, user=request.user)
    if not created:
        vote.vote_pour = not vote.vote_pour
        vote.save()
    messages.success(request, f"Votre vote pour {prop.lieu.nom} a été enregistré dans la base de données !")
    return redirect('itineraries:group_trip_detail', code=prop.sortie.code_invitation)


# =====================================================================
# IA-1, IA-2, NON-IA-1, N4, N5 : OPTIMISATION, DIAGNOSTIC, EXPORTS & ADMIN
# =====================================================================

@login_required
@require_POST
def itinerary_optimize(request, pk):
    """IA-1 : Réordonne les étapes par heuristique TSPTW."""
    itin = get_object_or_404(Itineraire, pk=pk)
    if not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)

    res = optimiser_itineraire_tsptw(itin, user=request.user)
    if res.get('optimized'):
        messages.success(
            request,
            f"Parcours optimisé par IA (TSPTW) : {res['after_distance_km']} km "
            f"({res['saved_min']} min économisées sur les trajets).",
        )
    else:
        messages.info(request, res.get('reason', "Optimisation impossible."))
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)


@login_required
@require_POST
def itinerary_fix_anomaly(request, pk):
    """IA-2 : Applique une correction en 1 clic détectée par l'assistant de cohérence."""
    itin = get_object_or_404(Itineraire, pk=pk)
    if not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Permission refusée.")
        return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)

    fix_action = request.POST.get('fix_action')
    etape_id = request.POST.get('etape_id') or None
    substitute_id = request.POST.get('substitute_id') or None
    msg = appliquer_correction_ia(itin, fix_action, etape_id=etape_id, substitute_id=substitute_id, user=request.user)
    messages.success(request, msg)
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)


def itinerary_export_pdf(request, lien_partage):
    """NON-IA-1 & N5 : Export PDF individuel d'un itinéraire."""
    itin = get_object_or_404(Itineraire, lien_partage=lien_partage)
    if not itin.est_public and not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Accès refusé à cet itinéraire privé.")
        return redirect('itineraries:itinerary_list')

    include_diag = _is_owner_or_admin(request.user, itin.user) or itin.est_public
    pdf_bytes = generer_pdf_itineraire(itin, include_diag=include_diag)
    resp = HttpResponse(pdf_bytes, content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="itineraire_{itin.id}.pdf"'
    return resp


def itinerary_export_ics(request, lien_partage):
    """NON-IA-1 : Export iCalendar (.ics) compatible Google / Apple Calendar."""
    itin = get_object_or_404(Itineraire, lien_partage=lien_partage)
    if not itin.est_public and not _is_owner_or_admin(request.user, itin.user):
        messages.error(request, "Accès refusé à cet itinéraire privé.")
        return redirect('itineraries:itinerary_list')

    ics_content = generer_ics_itineraire(itin)
    resp = HttpResponse(ics_content, content_type='text/calendar; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="itineraire_{itin.id}.ics"'
    return resp


@login_required
@email_verifie_requis
@require_POST
def favoris_to_itinerary(request, liste_id):
    """NON-IA-1 : Convertit une ListeFavoris en itinéraire en 1 clic."""
    liste = get_object_or_404(ListeFavoris, pk=liste_id, user=request.user)
    lieux = list(liste.lieux.filter(statut='ACTIF'))
    if not lieux:
        messages.warning(request, "Cette liste de favoris est vide.")
        return redirect('itineraries:favoris')

    budget = sum(float(l.prix_moyen or 0) for l in lieux) + 15.0
    itin = Itineraire.objects.create(
        user=request.user,
        titre=f"Circuit depuis '{liste.nom}'",
        description=f"Itinéraire généré depuis votre liste de favoris ({len(lieux)} lieux).",
        budget=round(budget, 2),
        mode_transport='MIXTE',
        est_public=True,
    )
    for idx, lieu in enumerate(lieux, start=1):
        Etape.objects.create(itineraire=itin, lieu=lieu, ordre=idx, duree_visite=60, mode_transport='PIED')

    _recalculer_itineraire(itin)
    messages.success(request, f"Itinéraire '{itin.titre}' créé avec {len(lieux)} étapes !")
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)


@login_required
@email_verifie_requis
@require_POST
def add_favorite_to_itinerary(request, spot_id):
    """NON-IA-1 : Ajoute un favori à un itinéraire existant."""
    spot = get_object_or_404(Lieu, pk=spot_id, statut='ACTIF')
    itin_id = request.POST.get('itineraire_id')
    if not itin_id:
        return redirect('itineraries:create_with_spot', spot_id=spot.id)
    itin = get_object_or_404(Itineraire, pk=itin_id, user=request.user)
    Etape.objects.create(
        itineraire=itin,
        lieu=spot,
        ordre=itin.etapes.count() + 1,
        duree_visite=60,
        mode_transport='PIED',
    )
    _recalculer_itineraire(itin)
    messages.success(request, f"'{spot.nom}' ajouté à '{itin.titre}' !")
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)


@login_required
@email_verifie_requis
def add_event_to_itinerary(request, event_id):
    """NON-IA-1 : Ajoute un événement comme étape d'un itinéraire (ou en crée un nouveau)."""
    event = get_object_or_404(Evenement, pk=event_id)
    itin_id = request.POST.get('itineraire_id') if request.method == 'POST' else None
    if itin_id and itin_id != 'new':
        itin = get_object_or_404(Itineraire, pk=itin_id, user=request.user)
    else:
        itin = Itineraire.objects.create(
            user=request.user,
            titre=f"Sortie : {event.titre}",
            description=f"Inclut l'événement '{event.titre}' à {event.lieu.nom}.",
            date=event.date_debut.date(),
            budget=round(float(event.prix or 0) + float(event.lieu.prix_moyen or 20), 2),
            mode_transport='MIXTE',
            est_public=True,
        )

    Etape.objects.create(
        itineraire=itin,
        lieu=event.lieu,
        evenement=event,
        ordre=itin.etapes.count() + 1,
        heure_arrivee=timezone.localtime(event.date_debut).time(),
        duree_visite=90,
        mode_transport='TAXI',
        notes=f"Événement : {event.titre}",
    )
    _recalculer_itineraire(itin)
    messages.success(request, f"L'événement '{event.titre}' a été ajouté à l'itinéraire '{itin.titre}' !")
    return redirect('itineraries:itinerary_detail', lien_partage=itin.lien_partage)


@login_required
def itinerary_admin_dashboard(request):
    """N4 : Tableau de bord administrateur avec recherche, filtres, tri et pagination."""
    if not _is_admin(request.user):
        messages.error(request, "Accès réservé aux administrateurs.")
        return redirect('itineraries:itinerary_list')

    filtered, filtres = _filtrer_trier_itineraires(request, Itineraire.objects.all())
    paginator = Paginator(filtered, 12)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'itineraries/itinerary_list.html', {
        'itineraires': page_obj,
        'page_obj': page_obj,
        'filtres': filtres,
        'categories': Categorie.objects.all(),
        'modes': Itineraire.MODE_TRANSPORT_CHOICES,
        'statuts': Itineraire.STATUT_CHOICES,
        'is_my_list': False,
        'is_admin_view': True,
    })


@login_required
def itinerary_export_bulk_pdf(request):
    """N5 : Export PDF groupé des itinéraires filtrés (réservé aux administrateurs)."""
    if not _is_admin(request.user):
        messages.error(request, "Accès réservé aux administrateurs.")
        return redirect('itineraries:itinerary_list')

    filtered, filtres = _filtrer_trier_itineraires(request, Itineraire.objects.all())
    pdf_bytes = generer_pdf_liste_itineraires(filtered, filtres_actifs=filtres)
    resp = HttpResponse(pdf_bytes, content_type='application/pdf')
    resp['Content-Disposition'] = 'attachment; filename="tunisspot_itineraires_export.pdf"'
    return resp
