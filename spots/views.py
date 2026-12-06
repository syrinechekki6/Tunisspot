import random
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q, Avg, Prefetch
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from .models import Lieu, Categorie, Quartier, Plat, Avis, Photo, Revendication, Signalement
from .forms import LieuForm, PlatForm, AvisForm, PhotoForm, RevendicationForm, SignalementForm
from events.models import Evenement, OffrePromotion
from itineraries.models import ListeFavoris
from users.ia_gouts import recommandations_accueil
from users.models import Utilisateur, Notification
from users.permissions import email_verifie_requis
from .permissions import is_admin, is_etablissement_owner, can_manage_lieu_and_menu, admin_required
from .services import (
    compute_lieu_completeness,
    generate_spots_csv_bytes,
    generate_spots_json_bytes,
    generate_spots_pdf_bytes,
    generate_spots_qr_base64,
    generate_spots_qr_png_bytes,
    get_avis_photos_menu_stats,
    get_catalogue_stats,
    get_spots_qr_connection_info,
    get_spots_qr_target_url,
    haversine_distance_km,
    notify_low_rating_review,
    process_signalement_quarantine,
    send_spot_creation_confirmation_email,
    suggest_dynamic_crowd_level,
    sync_lieu_budget_from_menu,
)
def home(request):
    top_spots = Lieu.objects.filter(statut='ACTIF').order_by('-note_moyenne')[:8]
    pepites = Lieu.objects.filter(statut='ACTIF', est_pepite_locale=True)[:3]
    if not pepites.exists():
        pepites = top_spots[:3]
    
    events = Evenement.objects.filter(date_fin__gte=timezone.now()).order_by('date_debut')[:4]
    total_spots = Lieu.objects.filter(statut='ACTIF').count()

    recommandations = None
    if request.user.is_authenticated:
        recommandations = recommandations_accueil(request.user)

    return render(request, 'spots/home.html', {
        'recommandations': recommandations,
        'top_spots': top_spots,
        'pepites': pepites,
        'events': events,
        'total_spots': total_spots,
    })


def guide_pratique(request):
    """Page Guide Pratique pour les touristes : urgences, usages, arnaques, arabe tunisien et pharmacies de garde."""
    urgence_numbers = [
        {
            'numero': '197',
            'titre': 'Police secours',
            'detail': 'Sûreté Nationale — urgences sécurité en zone urbaine (Tunis, La Marsa, Médina...).',
            'icon': 'fa-shield-halved',
            'color': 'rose',
        },
        {
            'numero': '190',
            'titre': 'SAMU / Urgences Médicales',
            'detail': 'Ambulances et secours médicaux d\'urgence 24h/24 et 7j/7.',
            'icon': 'fa-truck-medical',
            'color': 'red',
        },
        {
            'numero': '198',
            'titre': 'Protection Civile',
            'detail': 'Pompiers, incendies, accidents et opérations de secours.',
            'icon': 'fa-fire-extinguisher',
            'color': 'amber',
        },
        {
            'numero': '193',
            'titre': 'Garde Nationale',
            'detail': 'Secours et sécurité sur les axes routiers, autoroutes et zones périurbaines.',
            'icon': 'fa-car-on',
            'color': 'sky',
        },
    ]

    usages_locaux = [
        {
            'titre': 'Monnaie & Paiement (DT)',
            'icone': 'fa-coins',
            'texte': "La devise est le Dinar Tunisien (TND / DT). Gardez toujours de la monnaie (pièces et billets de 5 ou 10 DT) pour les taxis, cafés traditionnels et souks. Les cartes bancaires sont acceptées dans les hôtels, grands restaurants et centres commerciaux.",
        },
        {
            'titre': 'Pourboires (Bakchich)',
            'icone': 'fa-hand-holding-dollar',
            'texte': "Au restaurant, un pourboire de 5 à 10 % est apprécié si le service n'est pas inclus. Au café, laisser 0,5 à 1 DT est courant. En taxi, on arrondit souvent la course au dinar supérieur.",
        },
        {
            'titre': 'Horaires & Rythme de vie',
            'icone': 'fa-clock',
            'texte': "Le déjeuner a lieu entre 12h30 et 14h30 et le dîner souvent entre 20h00 et 22h30. Le vendredi midi (prière) et le dimanche, plusieurs commerces traditionnels ferment plus tôt. Pendant le Ramadan, la vie nocturne est très animée.",
        },
        {
            'titre': 'Hospitalité & Savoir-vivre',
            'icone': 'fa-mug-hot',
            'texte': "Les Tunisiens sont très accueillants : commencez vos échanges par un sourire et « Aslema » (Bonjour). Une tenue correcte (épaules et genoux couverts) est demandée pour les lieux religieux comme la Mosquée Zitouna.",
        },
        {
            'titre': 'Marchandage dans les Souks',
            'icone': 'fa-bag-shopping',
            'texte': "Dans la Médina de Tunis, la négociation est une tradition conviviale pour l'artisanat, jamais une obligation agressive. Dans les cafés, supermarchés, musées et boutiques modernes, les prix sont fixes.",
        },
        {
            'titre': 'Connectivité & Transports',
            'icone': 'fa-train',
            'texte': "Procurez-vous une carte SIM locale dès l'aéroport (Ooredoo, Tunisie Telecom, Orange). Pour vos trajets côtiers (Tunis Marine → La Goulette → Carthage → Sidi Bou Saïd → La Marsa), le train TGM reste économique et typique.",
        },
    ]

    arnaques_eviter = [
        {
            'titre': 'Taxi sans compteur enclenché',
            'niveau': 'Fréquent',
            'conseil': "Exigez toujours l'activation du compteur (« Khaddem el compteur, yaaychek ») dès que vous montez. À l'aéroport ou tard le soir, utilisez une application VTC reconnue (Bolt, InDrive) ou vérifiez le tarif de nuit (+50 % après 21h00).",
        },
        {
            'titre': 'Faux « guides » dans la Médina',
            'niveau': 'Classique',
            'conseil': "Méfiez-vous des inconnus qui vous disent que « la mosquée ou la rue est fermée aujourd'hui » pour vous orienter vers une boutique de tapis ou de parfums. Refusez poliment (« La, chokran ») et suivez les panneaux officiels.",
        },
        {
            'titre': 'Addition sans menu affiché',
            'niveau': 'Vigilance',
            'conseil': "Dans les zones très touristiques, demandez systématiquement la carte avec les tarifs affichés avant de commander (ou consultez les menus vérifiés directement sur les fiches TunisSpot).",
        },
        {
            'titre': '« Cadeaux gratuits » (jasmin, bracelets)',
            'niveau': 'Touristique',
            'conseil': "Si un vendeur vous tend un bouquet de jasmin ou un bracelet « en cadeau », il réclamera souvent une somme élevée ensuite. N'acceptez que si vous souhaitez acheter après avoir demandé le prix.",
        },
        {
            'titre': 'Change de devises hors circuit officiel',
            'niveau': 'Sécurité',
            'conseil': "Ne changez jamais d'argent dans la rue. Passez uniquement par les banques, distributeurs automatiques (DAB) ou bureaux de change agréés, et conservez le reçu de change pour reconvertir vos dinars au départ.",
        },
        {
            'titre': 'Confusion sur les billets tunisiens',
            'niveau': 'Attention',
            'conseil': "Prenez le temps de vérifier vos billets lors du rendu de monnaie (notamment entre 5, 10, 20 et 50 DT) surtout en soirée ou en taxi.",
        },
    ]

    phrases_arabes = [
        {'fr': 'Bonjour / Salut', 'phonetique': 'Aslema', 'ar': 'عسلامة', 'categorie': 'Salutation'},
        {'fr': 'Bienvenue', 'phonetique': 'Marhba', 'ar': 'مرحبا', 'categorie': 'Salutation'},
        {'fr': 'Merci / S’il te plaît (courant)', 'phonetique': 'Yaaychek', 'ar': 'يعيشك', 'categorie': 'Politesse'},
        {'fr': 'Merci beaucoup', 'phonetique': 'Chokran barcha', 'ar': 'شكراً برشا', 'categorie': 'Politesse'},
        {'fr': 'Excusez-moi / Pardon', 'phonetique': 'Samehni', 'ar': 'سامحني', 'categorie': 'Politesse'},
        {'fr': 'Oui / Non', 'phonetique': 'Ey / La', 'ar': 'إي / لا', 'categorie': 'Base'},
        {'fr': 'Au revoir', 'phonetique': 'Besslama', 'ar': 'بالسلامة', 'categorie': 'Salutation'},
        {'fr': 'Combien ça coûte ?', 'phonetique': 'B’qaddeh hedha ?', 'ar': 'بقداش هذا؟', 'categorie': 'Achat'},
        {'fr': 'C’est trop cher', 'phonetique': 'Ghali barcha', 'ar': 'غالي برشا', 'categorie': 'Achat'},
        {'fr': 'L’addition, s’il vous plaît', 'phonetique': 'El hisab, yaaychek', 'ar': 'الحساب يعيشك', 'categorie': 'Restaurant'},
        {'fr': 'C’est très bon / Délicieux !', 'phonetique': 'Bnin barcha !', 'ar': 'بنين برشا', 'categorie': 'Restaurant'},
        {'fr': 'De l’eau, s’il vous plaît', 'phonetique': 'Ma, yaaychek', 'ar': 'ماء يعيشك', 'categorie': 'Restaurant'},
        {'fr': 'Où se trouve... ?', 'phonetique': 'Win... ?', 'ar': 'وين...؟', 'categorie': 'Orientation'},
        {'fr': 'Mettez le compteur (taxi)', 'phonetique': 'Khaddem el compteur, yaaychek', 'ar': 'خدم الكونتور يعيشك', 'categorie': 'Transport'},
        {'fr': 'Arrêtez-vous ici', 'phonetique': 'Oqef houni', 'ar': 'وقف هوني', 'categorie': 'Transport'},
        {'fr': 'Tout droit / À droite / À gauche', 'phonetique': 'Toul / Al imin / Al isar', 'ar': 'طول / على اليمين / على اليسار', 'categorie': 'Orientation'},
        {'fr': 'Aidez-moi, s’il vous plaît', 'phonetique': 'Aawenni, yaaychek', 'ar': 'عاوني يعيشك', 'categorie': 'Urgence'},
        {'fr': 'Où est la pharmacie la plus proche ?', 'phonetique': 'Win aqrab pharmacie ?', 'ar': 'وين أقرب فارماسي؟', 'categorie': 'Santé'},
    ]

    pharmacies_zones = [
        {
            'zone': 'Tunis Centre & Médina',
            'quartiers': 'Avenue Habib Bourguiba, Lafayette, Bab Bhar, Médina',
            'type': 'Pharmacies de jour, de nuit & garde dimanche/fériés',
            'conseil': "Les pharmacies autour de l'Avenue Habib Bourguiba, de la Place Barcelone et de Lafayette assurent régulièrement les gardes de nuit et du week-end.",
            'map_query': 'Pharmacie+de+garde+Tunis+Centre+Habib+Bourguiba',
        },
        {
            'zone': 'La Marsa, Sidi Bou Saïd & Carthage',
            'quartiers': 'Marsa Plage, Marsa Ville, Sidi Bou Saïd, Carthage Byrsa',
            'type': 'Rotation hebdomadaire sur la banlieue nord',
            'conseil': "En soirée ou le dimanche, vérifiez le tableau de garde affiché sur la vitrine de la pharmacie la plus proche ou près de l'avenue Habib Bourguiba à La Marsa.",
            'map_query': 'Pharmacie+La+Marsa+Tunis',
        },
        {
            'zone': 'Les Berges du Lac 1 & 2',
            'quartiers': 'Lac 1, Lac 2, Kram, Aéroport Tunis-Carthage',
            'type': 'Garde nocturne & accès rapide depuis l’aéroport',
            'conseil': "Les artères principales du Lac 1 et du Lac 2 disposent de pharmacies faciles d'accès en taxi ou voiture, avec rotation affichée en vitrine.",
            'map_query': 'Pharmacie+Les+Berges+du+Lac+Tunis',
        },
        {
            'zone': 'El Menzah, Ennasr & Ariana',
            'quartiers': 'El Menzah 1-9, Ennasr 1 & 2, Manar, Ariana Centre',
            'type': 'Large réseau de pharmacies de nuit',
            'conseil': "L'avenue Hédi Nouira (Ennasr) et El Menzah concentrent de nombreuses pharmacies ; la croix verte allumée indique les officines ouvertes la nuit.",
            'map_query': 'Pharmacie+El+Menzah+Ennasr+Tunis',
        },
        {
            'zone': 'Le Bardo & Tunis Ouest',
            'quartiers': 'Le Bardo, Musée du Bardo, El Omrane, Manouba',
            'type': 'Proximité Musée du Bardo',
            'conseil': "Autour de la place du Bardo et de l'avenue Habib Bourguiba (Bardo), plusieurs officines se relaient la nuit et les jours fériés.",
            'map_query': 'Pharmacie+Le+Bardo+Tunis',
        },
    ]

    return render(request, 'spots/guide_pratique.html', {
        'urgence_numbers': urgence_numbers,
        'usages_locaux': usages_locaux,
        'arnaques_eviter': arnaques_eviter,
        'phrases_arabes': phrases_arabes,
        'pharmacies_zones': pharmacies_zones,
    })

def spot_list(request):
    # Pour l'admin : visibilité complète des lieux (y compris EN_ATTENTE pour modération)
    if request.user.is_authenticated and is_admin(request.user):
        spots = Lieu.objects.all()
    else:
        spots = Lieu.objects.filter(statut='ACTIF')
    
    # Query Search (Multi-critères : nom, description, adresse, quartier, catégorie, plats du menu)
    query = request.GET.get('q')
    if query:
        spots = spots.filter(
            Q(nom__icontains=query) | 
            Q(description__icontains=query) | 
            Q(adresse__icontains=query) |
            Q(quartier__nom__icontains=query) |
            Q(categorie__libelle__icontains=query) |
            Q(plats__nom__icontains=query)
        ).distinct()

    # Quartier filter
    quartier_nom = request.GET.get('quartier')
    if quartier_nom:
        spots = spots.filter(quartier__nom__iexact=quartier_nom)

    # Categorie filter
    categorie_slug = request.GET.get('categorie')
    if categorie_slug:
        spots = spots.filter(categorie__slug=categorie_slug)

    # Prix filter
    prix = request.GET.get('prix')
    if prix:
        spots = spots.filter(fourchette_prix=prix)

    # Note Min filter
    note_min = request.GET.get('note_min')
    if note_min:
        try:
            spots = spots.filter(note_moyenne__gte=float(note_min))
        except ValueError:
            pass

    # Pepite Locale filter
    pepite = request.GET.get('pepite')
    if pepite == '1':
        spots = spots.filter(est_pepite_locale=True)

    # Amenities
    if request.GET.get('terrasse') == '1':
        spots = spots.filter(terrasse=True)
    if request.GET.get('vue_mer') == '1':
        spots = spots.filter(vue_mer=True)
    if request.GET.get('wifi') == '1':
        spots = spots.filter(wifi=True)
    if request.GET.get('romantique') == '1':
        spots = spots.filter(ambiance_romantique=True)
    if request.GET.get('vegetarien') == '1':
        spots = spots.filter(vegetarien=True)
    if request.GET.get('acces_pmr') == '1':
        spots = spots.filter(acces_pmr=True)
    if request.GET.get('parking') == '1':
        spots = spots.filter(parking=True)
    if request.GET.get('climatisation') == '1':
        spots = spots.filter(climatisation=True)
    if request.GET.get('halal') == '1':
        spots = spots.filter(halal=True)

    foule = (request.GET.get('foule') or '').strip()
    if foule in {'Faible', 'Moyen', 'Élevé'}:
        spots = spots.filter(indice_foule=foule)

    catalogue_stats = get_catalogue_stats(spots_qs=spots)

    # Tri / Sorting (RF06)
    tri = request.GET.get('tri', 'note')
    if tri == 'note':
        spots = spots.order_by('-note_moyenne', '-nombre_avis')
    elif tri == 'populaire':
        spots = spots.order_by('-nombre_avis', '-note_moyenne')
    elif tri == 'prix_asc':
        spots = spots.order_by('prix_moyen')
    elif tri == 'prix_desc':
        spots = spots.order_by('-prix_moyen')
    elif tri == 'recent':
        spots = spots.order_by('-date_creation')

    ouvert_only = request.GET.get('ouvert') == '1'
    user_lat = request.GET.get('lat')
    user_lng = request.GET.get('lng')
    try:
        ref_lat = float(user_lat) if user_lat else None
        ref_lng = float(user_lng) if user_lng else None
    except ValueError:
        ref_lat = ref_lng = None

    spots_list = list(spots.select_related('categorie', 'quartier'))
    if ouvert_only:
        spots_list = [s for s in spots_list if s.est_ouvert]

    for s in spots_list:
        s.completude_score = compute_lieu_completeness(s)['score']
        if ref_lat is not None and ref_lng is not None:
            s.distance_km = haversine_distance_km(ref_lat, ref_lng, s.latitude, s.longitude)
        else:
            s.distance_km = None

    if tri == 'completude':
        spots_list.sort(key=lambda s: (-s.completude_score, -s.note_moyenne))
    elif tri == 'proximite' and ref_lat is not None and ref_lng is not None:
        spots_list.sort(key=lambda s: (s.distance_km if s.distance_km is not None else 9999.0, -s.note_moyenne))

    # Événements et Offres pour exploration unifiée
    type_filtre = request.GET.get('type', 'lieux')
    events = Evenement.objects.all().select_related('lieu', 'cree_par').order_by('-date_debut')
    offres = OffrePromotion.objects.all().select_related('lieu', 'cree_par').order_by('-reduction_pourcentage')

    if query:
        events = events.filter(Q(titre__icontains=query) | Q(description__icontains=query) | Q(lieu__nom__icontains=query))
        offres = offres.filter(Q(titre__icontains=query) | Q(description__icontains=query) | Q(lieu__nom__icontains=query) | Q(code_promo__icontains=query))

    total_results = len(spots_list)
    return render(request, 'spots/spot_list.html', {
        'spots': spots_list,
        'events': events,
        'offres': offres,
        'catalogue_stats': catalogue_stats,
        'total_results': total_results,
        'total_events': events.count(),
        'total_offres': offres.count(),
        'type_filtre': type_filtre,
        'query': query,
        'selected_quartier': quartier_nom,
        'selected_categorie': categorie_slug,
        'selected_prix': prix,
        'selected_note_min': note_min,
        'selected_tri': tri,
        'selected_foule': foule,
        'selected_ouvert': ouvert_only,
        'selected_pepite': pepite == '1',
        'selected_terrasse': request.GET.get('terrasse') == '1',
        'selected_vue_mer': request.GET.get('vue_mer') == '1',
        'selected_wifi': request.GET.get('wifi') == '1',
        'selected_romantique': request.GET.get('romantique') == '1',
        'selected_vegetarien': request.GET.get('vegetarien') == '1',
        'selected_acces_pmr': request.GET.get('acces_pmr') == '1',
        'selected_parking': request.GET.get('parking') == '1',
        'selected_climatisation': request.GET.get('climatisation') == '1',
        'selected_halal': request.GET.get('halal') == '1',
        'user_lat': user_lat or '',
        'user_lng': user_lng or '',
    })

def spot_detail(request, slug):
    spot = get_object_or_404(Lieu, slug=slug)
    
    # Workflow de validation : un lieu EN_ATTENTE n'est visible que par son auteur et l'Admin
    if spot.statut == 'EN_ATTENTE':
        if not (request.user.is_authenticated and (is_admin(request.user) or spot.proprietaire_id == request.user.id)):
            raise Http404("Ce lieu est en attente de validation par l'administration.")

    # Increment view counter
    stat, _ = spot.statistiques.get_or_create(date_stat=timezone.now().date())
    stat.nombre_vues += 1
    stat.save(update_fields=['nombre_vues'])

    is_favorite = False
    if request.user.is_authenticated:
        is_favorite = ListeFavoris.objects.filter(user=request.user, lieux=spot).exists()

    tri_avis = request.GET.get('tri_avis', 'recent')
    avis_order_map = {
        'recent': ('-date_publication',),
        'ancien': ('date_publication',),
        'note_desc': ('-note', '-date_publication'),
        'note_asc': ('note', '-date_publication'),
        'confiance': ('-score_confiance', '-date_publication'),
    }
    if tri_avis not in avis_order_map:
        tri_avis = 'recent'

    if request.user.is_authenticated and (is_admin(request.user) or spot.proprietaire_id == request.user.id):
        avis_qs = spot.avis.select_related('user').all()
    elif request.user.is_authenticated:
        avis_qs = spot.avis.select_related('user').filter(
            Q(statut_moderation='APPROUVE') | Q(user=request.user)
        )
    else:
        avis_qs = spot.avis.select_related('user').filter(statut_moderation='APPROUVE')

    q_avis = (request.GET.get('q_avis') or '').strip()
    if q_avis:
        avis_qs = avis_qs.filter(Q(commentaire__icontains=q_avis) | Q(user__username__icontains=q_avis))

    type_visiteur_filter = (request.GET.get('type_visiteur') or '').strip()
    if type_visiteur_filter in {'RESIDENT', 'TOURISTE'}:
        avis_qs = avis_qs.filter(type_visiteur=type_visiteur_filter)

    note_avis_filter = (request.GET.get('note_avis') or '').strip()
    if note_avis_filter in {'1', '2', '3', '4', '5'}:
        avis_qs = avis_qs.filter(note=int(note_avis_filter))
    else:
        note_avis_filter = ''

    avis_list = avis_qs.order_by(*avis_order_map[tri_avis])

    # Filtrage et tri des photos
    if request.user.is_authenticated and (is_admin(request.user) or spot.proprietaire_id == request.user.id):
        photos_qs = spot.photos.all()
    elif request.user.is_authenticated:
        photos_qs = spot.photos.filter(Q(statut_moderation='APPROUVE') | Q(user=request.user))
    else:
        photos_qs = spot.photos.filter(statut_moderation='APPROUVE')

    source_photo = (request.GET.get('source_photo') or '').strip()
    if source_photo in {'COMMUNAUTE', 'PROPRIETAIRE', 'GOOGLE'}:
        photos_qs = photos_qs.filter(source=source_photo)

    tri_photo = request.GET.get('tri_photo', 'recent')
    if tri_photo == 'source':
        photos_qs = photos_qs.order_by('source', '-date_ajout')
    else:
        photos_qs = photos_qs.order_by('-date_ajout')

    menu_avis_stats = get_avis_photos_menu_stats(spot)
    completude = compute_lieu_completeness(spot)
    affluence_suggeree = suggest_dynamic_crowd_level(spot)

    show_five_star_notif = bool(request.session.pop('show_five_star_avis_notif', False))

    return render(request, 'spots/spot_detail.html', {
        'spot': spot,
        'is_favorite': is_favorite,
        'avis_list': avis_list,
        'photos_list': photos_qs,
        'menu_avis_stats': menu_avis_stats,
        'completude': completude,
        'affluence_suggeree': affluence_suggeree,
        'selected_tri_avis': tri_avis,
        'q_avis': q_avis,
        'selected_type_visiteur': type_visiteur_filter,
        'selected_note_avis': note_avis_filter,
        'selected_source_photo': source_photo,
        'selected_tri_photo': tri_photo,
        'show_five_star_notif': show_five_star_notif,
    })

def random_spot(request):
    """Fonctionnalité signature de Win Tokhrej : 'Laisse le hasard choisir ta sortie !'"""
    spots = Lieu.objects.filter(statut='ACTIF')
    quartier_id = request.GET.get('quartier')
    if quartier_id:
        spots = spots.filter(quartier__nom=quartier_id)

    count = spots.count()
    spot = None
    if count > 0:
        random_index = random.randint(0, count - 1)
        spot = spots[random_index]

    return render(request, 'spots/random_spot.html', {
        'spot': spot,
        'selected_quartier': quartier_id,
    })


def export_spots(request):
    """Exporte toutes les listes de spots existantes en PDF, CSV ou JSON."""
    if request.user.is_authenticated and is_admin(request.user):
        spots_qs = Lieu.objects.all()
    elif request.user.is_authenticated:
        spots_qs = Lieu.objects.filter(Q(statut='ACTIF') | Q(proprietaire=request.user)).distinct()
    else:
        spots_qs = Lieu.objects.filter(statut='ACTIF')

    spots = (
        spots_qs.select_related('categorie', 'quartier')
        .prefetch_related(
            'plats',
            'dessertes__station',
            Prefetch(
                'offres',
                queryset=OffrePromotion.objects.filter(est_active=True).order_by('-reduction_pourcentage'),
                to_attr='offres_actives',
            ),
        )
        .order_by('categorie__libelle', '-note_moyenne', 'nom')
    )

    fmt = (request.GET.get('format') or 'pdf').strip().lower()
    if fmt == 'csv':
        content = generate_spots_csv_bytes(spots)
        response = HttpResponse(content, content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="tunisspot_spots.csv"'
        return response
    if fmt == 'json':
        content = generate_spots_json_bytes(spots)
        response = HttpResponse(content, content_type='application/json; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="tunisspot_spots.json"'
        return response

    content = generate_spots_pdf_bytes(spots)
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="tunisspot_spots.pdf"'
    return response


def spots_qr_page(request):
    """Page dédiée présentant le QR Code universel donnant accès à la liste détaillée de tous les spots."""
    qr_info = get_spots_qr_connection_info(request)
    qr_b64 = generate_spots_qr_base64(qr_info['url'])
    total_spots = Lieu.objects.filter(statut='ACTIF').count()
    return render(request, 'spots/spots_qr_page.html', {
        'qr_b64': qr_b64,
        'qr_target_url': qr_info['url'],
        'qr_mode': qr_info['mode'],
        'total_spots': total_spots,
    })


def spots_qr_image(request):
    """Retourne l'image PNG du QR Code des spots sans mise en cache."""
    qr_target_url = get_spots_qr_target_url(request)
    png_bytes = generate_spots_qr_png_bytes(qr_target_url)
    response = HttpResponse(png_bytes, content_type='image/png')
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    return response


def spots_qr_catalogue(request):
    """Page affichée après scan du QR Code : liste complète et détaillée de tous les spots actifs de TunisSpot."""
    spots = (
        Lieu.objects.filter(statut='ACTIF')
        .select_related('categorie', 'quartier')
        .prefetch_related(
            'plats',
            'dessertes__station__ligne',
            'evenements',
            Prefetch(
                'photos',
                queryset=Photo.objects.filter(statut_moderation='APPROUVE').order_by('-date_ajout'),
                to_attr='photos_approuvees',
            ),
            Prefetch(
                'avis',
                queryset=Avis.objects.filter(statut_moderation='APPROUVE')
                .select_related('user')
                .order_by('-date_publication'),
                to_attr='avis_approuves',
            ),
            Prefetch(
                'offres',
                queryset=OffrePromotion.objects.filter(est_active=True).order_by('-reduction_pourcentage'),
                to_attr='offres_actives',
            ),
        )
        .order_by('-note_moyenne', '-nombre_avis', 'nom')
    )
    categories = Categorie.objects.all()
    return render(request, 'spots/spots_qr_catalogue.html', {
        'spots': spots,
        'total_spots': spots.count(),
        'categories': categories,
    })

@login_required
@email_verifie_requis
def spot_create(request):
    if request.method == 'POST':
        form = LieuForm(request.POST)
        if form.is_valid():
            lieu = form.save(commit=False)
            lieu.proprietaire = request.user
            
            # Workflow de validation :
            if is_admin(request.user):
                lieu.statut = 'ACTIF'
                lieu.save()
                messages.success(request, f"Le spot '{lieu.nom}' a été publié immédiatement en tant qu'administrateur.")
            else:
                lieu.statut = 'EN_ATTENTE'
                lieu.save()
                
                # Notification envoyée aux administrateurs
                admins = Utilisateur.objects.filter(Q(is_staff=True) | Q(role='ADMIN')).distinct()
                for adm in admins:
                    Notification.objects.create(
                        user=adm,
                        titre=f"Nouveau lieu en attente : {lieu.nom}",
                        message=f"{request.user.username} a soumis '{lieu.nom}' pour validation.",
                        lien=f"/spot/{lieu.slug}/"
                    )
                messages.info(request, f"Votre lieu '{lieu.nom}' a été soumis avec succès ! Il est en attente de validation par l'administrateur.")

            email_result = send_spot_creation_confirmation_email(request.user, lieu)
            if email_result['ok']:
                messages.info(request, f"Un email de confirmation a été envoyé à {email_result['recipient']}.")
            elif email_result.get('error'):
                messages.warning(request, "Le lieu a été enregistré, mais l'email de confirmation n'a pas pu être envoyé.")

            return redirect('spots:spot_detail', slug=lieu.slug)
    else:
        form = LieuForm()

    return render(request, 'spots/spot_form.html', {'form': form, 'title': 'Proposer une nouvelle adresse à Tunis'})
@login_required
@email_verifie_requis
def spot_edit(request, pk):
    lieu = get_object_or_404(Lieu, pk=pk)
    if not (request.user.is_staff or request.user.role == 'ADMIN' or lieu.proprietaire == request.user):
        messages.error(request, "Vous n'avez pas la permission de modifier ce lieu.")
        return redirect('spots:spot_detail', slug=lieu.slug)

    if request.method == 'POST':
        form = LieuForm(request.POST, instance=lieu)
        if form.is_valid():
            form.save()
            messages.success(request, f"Le spot '{lieu.nom}' a été mis à jour.")
            return redirect('spots:spot_detail', slug=lieu.slug)
    else:
        form = LieuForm(instance=lieu)

    return render(request, 'spots/spot_form.html', {'form': form, 'title': f"Modifier {lieu.nom}", 'lieu': lieu})

@login_required
def spot_delete(request, pk):
    lieu = get_object_or_404(Lieu, pk=pk)
    if not (request.user.is_staff or request.user.role == 'ADMIN' or lieu.proprietaire == request.user):
        messages.error(request, "Permission refusée.")
        return redirect('spots:spot_detail', slug=lieu.slug)

    if request.method == 'POST':
        nom = lieu.nom
        lieu.delete()
        messages.success(request, f"Le spot '{nom}' a été supprimé.")
        return redirect('spots:spot_list')

    return render(request, 'spots/spot_confirm_delete.html', {'lieu': lieu})

# Fonctions utilitaires de contrôle des permissions
def can_manage_lieu_menu(user, lieu):
    """
    Règle stricte :
    - Un Admin gère tout.
    - Un compte Établissement gère UNIQUEMENT le menu de son propre lieu assigné.
    - Aucun autre compte ne peut modifier un menu tiers ou non assigné.
    """
    return can_manage_lieu_and_menu(user, lieu)

def can_manage_avis(user, avis):
    if not user.is_authenticated:
        return False
    if user.is_staff or getattr(user, 'role', '') == 'ADMIN':
        return True
    return avis.user == user

def can_manage_photo(user, photo):
    if not user.is_authenticated:
        return False
    if user.is_staff or getattr(user, 'role', '') == 'ADMIN':
        return True
    if photo.user == user:
        return True
    if photo.lieu and photo.lieu.proprietaire == user:
        return True
    return False

# VUE DÉDIÉE AU MENU NUMÉRIQUE DU SPOT
def spot_menu_detail(request, slug):
    """Accès direct et clair au menu d'un établissement précis (RF08) avec recherche, tri et stats."""
    spot = get_object_or_404(Lieu, slug=slug)
    # Même règle de visibilité que la fiche : un lieu EN_ATTENTE reste réservé à son auteur et à l'Admin
    if spot.statut == 'EN_ATTENTE' and not (is_admin(request.user) or spot.proprietaire_id == request.user.id):
        raise Http404("Ce lieu est en attente de validation par l'administration.")
    q_plat = (request.GET.get('q_plat') or '').strip()
    cat_filter = (request.GET.get('categorie_plat') or '').strip()
    prix_max_plat = (request.GET.get('prix_max_plat') or '').strip()
    populaire_only = request.GET.get('populaire') == '1'
    tri_plat = request.GET.get('tri_plat', 'categorie')

    plats_qs = spot.plats.all()
    if q_plat:
        plats_qs = plats_qs.filter(Q(nom__icontains=q_plat) | Q(description__icontains=q_plat))
    if cat_filter:
        plats_qs = plats_qs.filter(categorie_plat=cat_filter)
    if prix_max_plat:
        try:
            plats_qs = plats_qs.filter(prix__lte=float(prix_max_plat))
        except ValueError:
            prix_max_plat = ''
    if populaire_only:
        plats_qs = plats_qs.filter(est_populaire=True)

    if tri_plat == 'prix_asc':
        plats_qs = plats_qs.order_by('prix', 'nom')
    elif tri_plat == 'prix_desc':
        plats_qs = plats_qs.order_by('-prix', 'nom')
    elif tri_plat == 'populaire':
        plats_qs = plats_qs.order_by('-est_populaire', 'prix')
    else:
        plats_qs = plats_qs.order_by('categorie_plat', 'prix')

    categories = ['Spécialité Tunisienne', 'Entrée', 'Plat principal', 'Dessert', 'Boisson']
    menu_par_cat = {}
    for cat in categories:
        plats = plats_qs.filter(categorie_plat=cat)
        if plats.exists():
            menu_par_cat[cat] = plats
    autres = plats_qs.exclude(categorie_plat__in=categories)
    if autres.exists():
        menu_par_cat['Autres délices'] = autres

    can_manage = can_manage_lieu_menu(request.user, spot)
    menu_stats = get_avis_photos_menu_stats(spot)

    # Incrémenter les stats de vue du menu
    stat, _ = spot.statistiques.get_or_create(date_stat=timezone.now().date())
    stat.nombre_clics_menu += 1
    stat.save(update_fields=['nombre_clics_menu'])

    return render(request, 'spots/spot_menu.html', {
        'spot': spot,
        'menu_par_cat': menu_par_cat,
        'can_manage': can_manage,
        'menu_stats': menu_stats,
        'plat_categories': Plat.CATEGORIE_PLAT_CHOICES,
        'q_plat': q_plat,
        'selected_cat_plat': cat_filter,
        'prix_max_plat': prix_max_plat,
        'populaire_only': populaire_only,
        'selected_tri_plat': tri_plat,
    })

# CRUD PLATS / MENUS NUMÉRIQUES
@login_required
@email_verifie_requis
def plat_create(request, lieu_id):
    lieu = get_object_or_404(Lieu, pk=lieu_id)
    if not can_manage_lieu_menu(request.user, lieu):
        messages.error(request, "Seul le propriétaire de cet établissement ou l'administrateur peut modifier le menu.")
        return redirect('spots:spot_detail', slug=lieu.slug)

    if request.method == 'POST':
        form = PlatForm(request.POST)
        if form.is_valid():
            plat = form.save(commit=False)
            plat.lieu = lieu
            plat.save()
            sync_lieu_budget_from_menu(lieu)
            messages.success(request, f"Le plat '{plat.nom}' a été ajouté au menu de {lieu.nom}.")
            return redirect('spots:spot_detail', slug=lieu.slug)
    else:
        form = PlatForm()

    return render(request, 'spots/plat_form.html', {'form': form, 'lieu': lieu, 'title': f"Ajouter un plat au menu de {lieu.nom}"})

@login_required
@email_verifie_requis
def plat_edit(request, pk):
    plat = get_object_or_404(Plat, pk=pk)
    if not can_manage_lieu_menu(request.user, plat.lieu):
        messages.error(request, "Permission refusée : vous ne pouvez pas modifier ce plat.")
        return redirect('spots:spot_detail', slug=plat.lieu.slug)

    if request.method == 'POST':
        form = PlatForm(request.POST, instance=plat)
        if form.is_valid():
            form.save()
            sync_lieu_budget_from_menu(plat.lieu)
            messages.success(request, f"Le plat '{plat.nom}' a été mis à jour avec succès.")
            return redirect('spots:spot_detail', slug=plat.lieu.slug)
    else:
        form = PlatForm(instance=plat)

    return render(request, 'spots/plat_form.html', {'form': form, 'lieu': plat.lieu, 'title': f"Modifier {plat.nom}"})

@login_required
def plat_delete(request, pk):
    plat = get_object_or_404(Plat, pk=pk)
    if not can_manage_lieu_menu(request.user, plat.lieu):
        messages.error(request, "Permission refusée : vous ne pouvez pas supprimer ce plat.")
        return redirect('spots:spot_detail', slug=plat.lieu.slug)

    lieu = plat.lieu
    lieu_slug = lieu.slug
    if request.method == 'POST':
        nom = plat.nom
        plat.delete()
        sync_lieu_budget_from_menu(lieu)
        messages.success(request, f"Le plat '{nom}' a été supprimé du menu.")
        return redirect('spots:spot_detail', slug=lieu_slug)

    return render(request, 'spots/plat_confirm_delete.html', {'plat': plat})

# CRUD AVIS (AVEC MODIFICATION ET SUPPRESSION)
@login_required
@email_verifie_requis
def avis_create(request, lieu_id):
    lieu = get_object_or_404(Lieu, pk=lieu_id)
    existing_avis = Avis.objects.filter(
        lieu=lieu,
        user=request.user,
        statut_moderation__in=['APPROUVE', 'EN_ATTENTE'],
    ).first()
    if existing_avis:
        messages.info(
            request,
            f"Vous avez déjà publié un avis sur {lieu.nom}. Vous pouvez le mettre à jour directement ici."
        )
        return redirect('spots:avis_edit', pk=existing_avis.pk)

    if request.method == 'POST':
        form = AvisForm(request.POST)
        if form.is_valid():
            avis = form.save(commit=False)
            avis.lieu = lieu
            avis.user = request.user
            avis.save()

            # Bonus points découverte
            request.user.points += 15
            request.user.save(update_fields=['points'])

            Notification.objects.create(
                user=request.user,
                titre="Wow ! 5 étoiles ! 🎉" if avis.note == 5 else "Avis publié !",
                message=(
                    f"Merci pour votre excellente évaluation de {lieu.nom} ! (+15 points)"
                    if avis.note == 5
                    else f"Merci pour votre évaluation de {lieu.nom}. Vous remportez +15 points !"
                ),
                lien=f"/spot/{lieu.slug}/"
            )

            notify_low_rating_review(avis)

            if avis.note == 5:
                request.session['show_five_star_avis_notif'] = True
            else:
                messages.success(request, "Votre avis a été publié avec succès ! (+15 points)")
            return redirect('spots:spot_detail', slug=lieu.slug)
        if not getattr(form, 'hostile_words_detected', None):
            messages.error(request, "La publication de votre avis a été bloquée. Veuillez modifier votre commentaire et réessayer.")
    else:
        form = AvisForm()

    return render(request, 'spots/avis_form.html', {'form': form, 'lieu': lieu, 'title': f"Noter {lieu.nom}"})

def _get_safe_next_url(request, fallback_url):
    next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return fallback_url


@login_required
def avis_history(request):
    """Historique des avis publiés par l'utilisateur connecté."""
    all_user_avis = Avis.objects.filter(user=request.user)
    total_avis = all_user_avis.count()
    avg_val = all_user_avis.aggregate(avg=Avg('note'))['avg']
    note_moyenne = round(avg_val, 1) if avg_val is not None else 0.0
    total_cinq_etoiles = all_user_avis.filter(note=5).count()

    avis_qs = (
        all_user_avis
        .select_related('lieu', 'lieu__categorie', 'lieu__quartier')
        .prefetch_related('versions')
        .order_by('-date_publication')
    )

    query = (request.GET.get('q') or '').strip()
    if query:
        avis_qs = avis_qs.filter(lieu__nom__icontains=query)

    selected_note = (request.GET.get('note') or '').strip()
    if selected_note in {'1', '2', '3', '4', '5'}:
        avis_qs = avis_qs.filter(note=int(selected_note))
    else:
        selected_note = ''

    paginator = Paginator(avis_qs, 6)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'spots/avis_history.html', {
        'page_obj': page_obj,
        'avis_list': page_obj.object_list,
        'total_avis': total_avis,
        'note_moyenne': note_moyenne,
        'total_cinq_etoiles': total_cinq_etoiles,
        'query': query,
        'selected_note': selected_note,
        'filtered_count': paginator.count,
    })


@login_required
@email_verifie_requis
def avis_edit(request, pk):
    avis = get_object_or_404(Avis, pk=pk)
    if not can_manage_avis(request.user, avis):
        messages.error(request, "Vous ne pouvez modifier que vos propres avis.")
        return redirect('spots:spot_detail', slug=avis.lieu.slug)

    default_url = reverse('spots:spot_detail', kwargs={'slug': avis.lieu.slug})
    next_url = _get_safe_next_url(request, default_url)

    if request.method == 'POST':
        previous_note = avis.note
        form = AvisForm(request.POST, instance=avis)
        if form.is_valid():
            avis = form.save()
            if previous_note >= 2 and avis.note < 2:
                notify_low_rating_review(avis)
            messages.success(request, "Votre avis a été mis à jour avec succès.")
            return redirect(next_url)
        if not getattr(form, 'hostile_words_detected', None):
            messages.error(request, "La mise à jour de votre avis a été bloquée. Veuillez modifier votre commentaire et réessayer.")
    else:
        form = AvisForm(instance=avis)

    return render(request, 'spots/avis_form.html', {
        'form': form,
        'lieu': avis.lieu,
        'title': f"Modifier mon avis sur {avis.lieu.nom}",
        'is_edit': True,
        'next_url': next_url,
    })

@login_required
def avis_delete(request, pk):
    avis = get_object_or_404(Avis, pk=pk)
    if not can_manage_avis(request.user, avis):
        messages.error(request, "Vous ne pouvez supprimer que vos propres avis.")
        return redirect('spots:spot_detail', slug=avis.lieu.slug)

    lieu = avis.lieu
    default_url = reverse('spots:spot_detail', kwargs={'slug': lieu.slug})
    next_url = _get_safe_next_url(request, default_url)

    if request.method == 'POST':
        avis.delete()
        lieu.calculer_note_moyenne()
        messages.success(request, "Votre avis a été supprimé.")
        return redirect(next_url)

    return render(request, 'spots/avis_confirm_delete.html', {'avis': avis, 'next_url': next_url})

# CRUD PHOTOS DE LA COMMUNAUTÉ ET DU PROPRIÉTAIRE
@login_required
@email_verifie_requis
def photo_create(request, lieu_id):
    lieu = get_object_or_404(Lieu, pk=lieu_id)
    if request.method == 'POST':
        form = PhotoForm(request.POST)
        if form.is_valid():
            photo = form.save(commit=False)
            photo.lieu = lieu
            photo.user = request.user
            if lieu.proprietaire == request.user:
                photo.source = 'PROPRIETAIRE'
                photo.statut_moderation = 'APPROUVE'
            else:
                photo.source = 'COMMUNAUTE'
                if is_admin(request.user) or getattr(request.user, 'est_guide_local', False):
                    photo.statut_moderation = 'APPROUVE'
                else:
                    photo.statut_moderation = 'EN_ATTENTE'
            photo.save()

            request.user.points += 10
            request.user.save(update_fields=['points'])

            if photo.statut_moderation == 'APPROUVE':
                messages.success(request, f"Votre photo pour {lieu.nom} a été ajoutée et publiée ! (+10 points)")
            else:
                messages.info(request, f"Votre photo pour {lieu.nom} a été ajoutée et est en attente de modération (+10 points).")
            return redirect('spots:spot_detail', slug=lieu.slug)
    else:
        form = PhotoForm()

    return render(request, 'spots/photo_form.html', {'form': form, 'lieu': lieu, 'title': f"Ajouter une photo de {lieu.nom}"})

@login_required
@email_verifie_requis
def photo_edit(request, pk):
    photo = get_object_or_404(Photo, pk=pk)
    if not can_manage_photo(request.user, photo):
        messages.error(request, "Vous n'avez pas la permission de modifier cette photo.")
        return redirect('spots:spot_detail', slug=photo.lieu.slug)

    if request.method == 'POST':
        form = PhotoForm(request.POST, instance=photo)
        if form.is_valid():
            form.save()
            messages.success(request, "La légende de la photo a été mise à jour.")
            return redirect('spots:spot_detail', slug=photo.lieu.slug)
    else:
        form = PhotoForm(instance=photo)

    return render(request, 'spots/photo_form.html', {'form': form, 'lieu': photo.lieu, 'title': f"Modifier la photo de {photo.lieu.nom}", 'is_edit': True})

@login_required
def photo_delete(request, pk):
    photo = get_object_or_404(Photo, pk=pk)
    if not can_manage_photo(request.user, photo):
        messages.error(request, "Vous n'avez pas la permission de supprimer cette photo.")
        return redirect('spots:spot_detail', slug=photo.lieu.slug)

    lieu_slug = photo.lieu.slug
    if request.method == 'POST':
        photo.delete()
        messages.success(request, "La photo a été supprimée.")
        return redirect('spots:spot_detail', slug=lieu_slug)

    return render(request, 'spots/photo_confirm_delete.html', {'photo': photo})

# REVENDICATION DE FICHE PROPRIÉTAIRE (RF30)
@login_required
@email_verifie_requis
def claim_spot(request, lieu_id):
    lieu = get_object_or_404(Lieu, pk=lieu_id)
    if lieu.proprietaire_id == request.user.id:
        messages.info(request, f"Vous êtes déjà le propriétaire enregistré de {lieu.nom}.")
        return redirect('spots:spot_detail', slug=lieu.slug)

    pending_existing = Revendication.objects.filter(
        lieu=lieu,
        user=request.user,
        statut='EN_ATTENTE',
    ).exists()
    if pending_existing:
        messages.warning(request, f"Vous avez déjà une demande de revendication en cours pour {lieu.nom}.")
        return redirect('spots:spot_detail', slug=lieu.slug)

    if request.method == 'POST':
        form = RevendicationForm(request.POST)
        if form.is_valid():
            rev = form.save(commit=False)
            rev.lieu = lieu
            rev.user = request.user
            rev.save()
            messages.success(request, "Votre demande de revendication a été envoyée aux modérateurs. Vous serez notifié après vérification.")
            return redirect('spots:spot_detail', slug=lieu.slug)
    else:
        form = RevendicationForm()

    return render(request, 'spots/claim_form.html', {'form': form, 'lieu': lieu})

# SIGNALEMENT D'UN SPOT OU CONTENU (RF22)
def signalement_create(request, lieu_id):
    lieu = get_object_or_404(Lieu, pk=lieu_id)
    avis_id = request.GET.get('avis_id') or request.POST.get('avis_id')
    target_avis = None
    if avis_id and str(avis_id).isdecimal():
        target_avis = Avis.objects.filter(pk=avis_id, lieu=lieu).first()

    if request.method == 'POST':
        form = SignalementForm(request.POST)
        if form.is_valid():
            sig = form.save(commit=False)
            sig.lieu = lieu
            sig.avis = target_avis
            if request.user.is_authenticated:
                sig.user = request.user
            sig.save()
            quarantined = process_signalement_quarantine(sig)
            if quarantined:
                messages.warning(
                    request,
                    "Merci pour votre signalement. Cet avis a atteint le seuil critique et a été suspendu pour modération."
                )
            else:
                messages.success(request, "Merci pour votre signalement. Notre équipe de modération va vérifier l'information.")
            return redirect('spots:spot_detail', slug=lieu.slug)
    else:
        initial = {'motif': 'SPAM_AVIS'} if target_avis else {}
        form = SignalementForm(initial=initial)

    return render(request, 'spots/signalement_form.html', {'form': form, 'lieu': lieu, 'target_avis': target_avis})
