"""Gestion du réseau : listes (recherche, filtres, tri, pagination, export), CRUD et outils métier."""
from datetime import datetime, time, timedelta
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import alertes, exports, reseau, simulation
from .forms import (AccessibiliteForm, DepartsForm, DesserteForm, FiltreDessertes, FiltreLignes, FiltreMoyens,
                    FiltrePerturbations, FiltreStations, FiltreTrajets, ItineraireForm, LigneForm, MoyenTransportForm,
                    PerturbationForm, SimulationForm)
from .horaires import est_pointe
from .models import Abonnement, LieuStation, Ligne, MoyenTransport, Perturbation, Station, TrajetHistorique

TAILLES_PAGE = (10, 25, 50)


def est_admin(user):
    return user.is_authenticated and (user.is_staff or user.role == 'ADMIN')


def admin_requis(vue):
    @login_required
    @wraps(vue)
    def enveloppe(request, *args, **kwargs):
        if not est_admin(request.user):
            messages.error(request, "Accès réservé aux administrateurs.")
            return redirect('transports:comparator')
        return vue(request, *args, **kwargs)
    return enveloppe


def _rechercher(qs, texte, champs):
    """Chaque mot saisi doit apparaître dans au moins un des champs."""
    for mot in (texte or '').split():
        condition = Q()
        for champ in champs:
            condition |= Q(**{f'{champ}__icontains': mot})
        qs = qs.filter(condition)
    return qs


def _trier(qs, form):
    code = form.cleaned_data.get('tri') or next(iter(form.TRIS))
    return qs.order_by(*form.TRIS[code][1], 'pk')


def _criteres(form):
    lignes = []
    for nom, champ in form.fields.items():
        valeur = form.cleaned_data.get(nom)
        if valeur in (None, '') or nom == 'tri':
            continue
        if isinstance(champ, forms.DateField):
            valeur = f'{valeur:%d/%m/%Y}'
        elif isinstance(champ, forms.ChoiceField) and not isinstance(champ, forms.ModelChoiceField):
            valeur = dict(champ.choices)[valeur]
        lignes.append((champ.label, str(valeur)))
    tri = form.cleaned_data.get('tri') or next(iter(form.TRIS))
    return lignes + [('Tri', form.TRIS[tri][0])]


def _liste(request, *, qs, form, titre, fichier, colonnes, actions=None, creation=None, exportable=True,
           actions_post=()):
    """Affiche ou exporte une liste. `colonnes` : (libellé, largeur PDF, fonction(objet))."""
    entetes = [c[0] for c in colonnes]

    def valeurs(objet):
        return [fonction(objet) for _, _, fonction in colonnes]

    format_export = request.GET.get('export')
    if format_export in ('csv', 'pdf') and exportable:
        if not request.user.is_authenticated:
            return redirect(f"{reverse('users:login')}?next={request.path}")
        lignes = [valeurs(o) for o in qs]
        if format_export == 'csv':
            return exports.reponse_csv(fichier, entetes, lignes)
        return exports.reponse_pdf(fichier, titre, entetes, lignes, [c[1] for c in colonnes],
                                   _criteres(form), request.user)

    taille = request.GET.get('par', '')
    taille = int(taille) if taille in map(str, TAILLES_PAGE) else TAILLES_PAGE[0]
    page = Paginator(qs, taille).get_page(request.GET.get('page'))
    return render(request, 'transports/liste.html', {
        'titre': titre,
        'form': form,
        'entetes': entetes,
        'lignes': [{'valeurs': valeurs(o), 'actions': actions(o) if actions else []} for o in page],
        'avec_actions': actions is not None,
        'page_obj': page,
        'taille': taille,
        'tailles': TAILLES_PAGE,
        'creation': creation,
        'exportable': exportable and request.user.is_authenticated,
        'actions_post': actions_post,
    })


def _actions(request, nom, objet):
    if not est_admin(request.user):
        return []
    return [
        ('Modifier', reverse(f'transports:{nom}_edit', args=[objet.pk]), 'pen'),
        ('Supprimer', reverse(f'transports:{nom}_delete', args=[objet.pk]), 'trash'),
    ]


def stations(request):
    form = FiltreStations(request.GET)
    form.is_valid()
    c = form.cleaned_data
    qs = Station.objects.select_related('ligne').annotate(nb_lieux=Count('lieux_proches'))
    qs = _rechercher(qs, c.get('q'), ['nom', 'ligne__nom', 'ligne__code'])
    if c.get('type'):
        qs = qs.filter(type=c['type'])
    if c.get('ligne'):
        qs = qs.filter(ligne=c['ligne'])
    if c.get('sans_ligne'):
        qs = qs.filter(ligne__isnull=c['sans_ligne'] == 'oui')
    admin = est_admin(request.user)
    return _liste(
        request, qs=_trier(qs, form), form=form, titre='Stations', fichier='stations',
        colonnes=[
            ('Station', 30, lambda s: s.nom),
            ('Type', 18, lambda s: s.get_type_display()),
            ('Ligne', 14, lambda s: s.ligne.code if s.ligne else '-'),
            ('Position', 10, lambda s: s.ordre),
            ('Latitude', 14, lambda s: f'{s.latitude:.5f}'),
            ('Longitude', 14, lambda s: f'{s.longitude:.5f}'),
            ('Lieux desservis', 14, lambda s: s.nb_lieux),
        ],
        actions=(lambda s: _actions(request, 'station', s)) if admin else None,
        creation=('Ajouter une station', reverse('transports:station_create')) if admin else None,
    )


def lignes(request):
    form = FiltreLignes(request.GET)
    form.is_valid()
    c = form.cleaned_data
    qs = Ligne.objects.select_related('moyen_transport').annotate(nb_stations=Count('stations'))
    qs = _rechercher(qs, c.get('q'), ['code', 'nom', 'moyen_transport__nom'])
    if c.get('moyen'):
        qs = qs.filter(moyen_transport=c['moyen'])
    if c.get('avec_trace'):
        qs = qs.exclude(trace='') if c['avec_trace'] == 'oui' else qs.filter(trace='')
    admin = est_admin(request.user)
    return _liste(
        request, qs=_trier(qs, form), form=form, titre='Lignes', fichier='lignes',
        colonnes=[
            ('Code', 10, lambda l: l.code),
            ('Nom', 34, lambda l: l.nom),
            ('Moyen de transport', 28, lambda l: l.moyen_transport.nom),
            ('Stations', 9, lambda l: l.nb_stations),
            ('Service', 14, lambda l: f'{l.premier_depart:%H:%M} - {l.dernier_depart:%H:%M}'),
            ('Fréquence', 14, lambda l: f'{l.frequence_pointe_min} / {l.frequence_creuse_min} min'),
        ],
        actions=lambda l: [('Analyse', reverse('transports:ligne_analyse', args=[l.pk]), 'chart-line')]
                          + _actions(request, 'ligne', l),
        creation=('Ajouter une ligne', reverse('transports:ligne_create')) if admin else None,
    )


def moyens(request):
    form = FiltreMoyens(request.GET)
    form.is_valid()
    c = form.cleaned_data
    qs = _rechercher(MoyenTransport.objects.all(), c.get('q'), ['nom', 'confort', 'description'])
    if c.get('ecologique'):
        qs = qs.filter(ecologique=c['ecologique'] == 'oui')
    if c.get('tarif_max') is not None:
        qs = qs.filter(tarif_base_tnd__lte=c['tarif_max'])
    admin = est_admin(request.user)
    return _liste(
        request, qs=_trier(qs, form), form=form, titre='Moyens de transport', fichier='moyens_transport',
        colonnes=[
            ('Nom', 35, lambda m: m.nom),
            ('Vitesse (km/h)', 14, lambda m: f'{m.vitesse_moyenne_kmh:g}'),
            ('Base (DT)', 12, lambda m: f'{m.tarif_base_tnd:.3f}'),
            ('Par km (DT)', 12, lambda m: f'{m.tarif_km_tnd:.3f}'),
            ('Confort', 12, lambda m: m.confort),
            ('Écologique', 12, lambda m: 'Oui' if m.ecologique else 'Non'),
        ],
        actions=(lambda m: _actions(request, 'moyen', m)) if admin else None,
        creation=('Ajouter un moyen', reverse('transports:moyen_create')) if admin else None,
    )


def dessertes(request):
    form = FiltreDessertes(request.GET)
    form.is_valid()
    c = form.cleaned_data
    qs = LieuStation.objects.select_related('lieu', 'station').filter(lieu__statut='ACTIF')
    qs = _rechercher(qs, c.get('q'), ['lieu__nom', 'station__nom'])
    if c.get('station'):
        qs = qs.filter(station=c['station'])
    if c.get('distance_max') is not None:
        qs = qs.filter(distance_metres__lte=c['distance_max'])
    admin = est_admin(request.user)
    return _liste(
        request, qs=_trier(qs, form), form=form, titre='Lieux desservis', fichier='dessertes',
        colonnes=[
            ('Lieu', 40, lambda d: d.lieu.nom),
            ('Station', 35, lambda d: d.station.nom),
            ('Distance (m)', 14, lambda d: d.distance_metres),
            ('Marche (min)', 14, lambda d: d.temps_marche_minutes),
        ],
        actions=(lambda d: _actions(request, 'desserte', d)) if admin else None,
        creation=('Ajouter une desserte', reverse('transports:desserte_create')) if admin else None,
    )


@login_required
def historique(request):
    """Chaque usager voit ses recherches ; l'administrateur voit toutes les recherches."""
    form = FiltreTrajets(request.GET)
    form.is_valid()
    c = form.cleaned_data
    admin = est_admin(request.user)
    qs = TrajetHistorique.objects.select_related('user')
    if not admin:
        qs = qs.filter(user=request.user)
    champs = ['depart_nom', 'arrivee_nom'] + (['user__username'] if admin else [])
    qs = _rechercher(qs, c.get('q'), champs)
    if c.get('du'):
        qs = qs.filter(date_recherche__date__gte=c['du'])
    if c.get('au'):
        qs = qs.filter(date_recherche__date__lte=c['au'])
    if c.get('distance_min') is not None:
        qs = qs.filter(distance_km__gte=c['distance_min'])
    if c.get('distance_max') is not None:
        qs = qs.filter(distance_km__lte=c['distance_max'])

    colonnes = [
        ('Date', 18, lambda t: f'{timezone.localtime(t.date_recherche):%d/%m/%Y %H:%M}'),
        ('Départ', 30, lambda t: t.depart_nom),
        ('Arrivée', 30, lambda t: t.arrivee_nom),
        ('Distance (km)', 14, lambda t: t.distance_km),
        ('Durée (min)', 12, lambda t: t.duree_minutes),
        ('Coût (DT)', 12, lambda t: f'{t.cout_estime_tnd:.3f}'),
    ]
    if admin:
        colonnes.insert(1, ('Usager', 18, lambda t: t.user.username if t.user else '-'))
    return _liste(
        request, qs=_trier(qs, form), form=form, titre='Historique des trajets', fichier='trajets',
        colonnes=colonnes,
        actions=lambda t: [('Supprimer', reverse('transports:trajet_delete', args=[t.pk]), 'trash')],
    )


# CRUD

def _formulaire(request, classe, instance, titre, retour, gabarit='transports/objet_form.html', contexte=None,
                apres=None):
    form = classe(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        objet = form.save(commit=False)
        if isinstance(objet, Perturbation) and objet.auteur_id is None:
            objet.auteur = request.user
        objet.save()
        messages.success(request, "Enregistrement effectué.")
        if apres:
            apres(objet)
        return redirect(retour)
    return render(request, gabarit, {'form': form, 'titre': titre, 'retour': reverse(retour), **(contexte or {})})


def _contexte_trace(ligne):
    stations = ligne.stations.order_by('ordre') if ligne else Station.objects.none()
    return {'stations_ligne': [{'nom': s.nom, 'lat': s.latitude, 'lng': s.longitude} for s in stations]}


def _suppression(request, objet, retour, consequence=''):
    if request.method == 'POST':
        objet.delete()
        messages.success(request, "Suppression effectuée.")
        return redirect(retour)
    return render(request, 'transports/objet_supprimer.html', {
        'objet': objet, 'consequence': consequence, 'retour': reverse(retour),
    })


@admin_requis
def ligne_create(request):
    return _formulaire(request, LigneForm, None, 'Ajouter une ligne', 'transports:lignes',
                       'transports/ligne_form.html', _contexte_trace(None))


@admin_requis
def ligne_edit(request, pk):
    ligne = get_object_or_404(Ligne, pk=pk)
    return _formulaire(request, LigneForm, ligne, f'Modifier la ligne {ligne.code}', 'transports:lignes',
                       'transports/ligne_form.html', _contexte_trace(ligne))


@admin_requis
def ligne_delete(request, pk):
    ligne = get_object_or_404(Ligne, pk=pk)
    return _suppression(request, ligne, 'transports:lignes',
                        f'{ligne.stations.count()} station(s) resteront enregistrées sans ligne.')


@admin_requis
def moyen_create(request):
    return _formulaire(request, MoyenTransportForm, None, 'Ajouter un moyen de transport', 'transports:moyens')


@admin_requis
def moyen_edit(request, pk):
    moyen = get_object_or_404(MoyenTransport, pk=pk)
    return _formulaire(request, MoyenTransportForm, moyen, f'Modifier {moyen.nom}', 'transports:moyens')


@admin_requis
def moyen_delete(request, pk):
    moyen = get_object_or_404(MoyenTransport, pk=pk)
    return _suppression(request, moyen, 'transports:moyens',
                        f'{moyen.lignes.count()} ligne(s) rattachée(s) seront également supprimées.')


@admin_requis
def desserte_create(request):
    return _formulaire(request, DesserteForm, None, 'Ajouter une desserte', 'transports:dessertes')


@admin_requis
def desserte_edit(request, pk):
    desserte = get_object_or_404(LieuStation, pk=pk)
    return _formulaire(request, DesserteForm, desserte, 'Modifier la desserte', 'transports:dessertes')


@admin_requis
def desserte_delete(request, pk):
    return _suppression(request, get_object_or_404(LieuStation, pk=pk), 'transports:dessertes')


@admin_requis
def perturbation_create(request):
    def prevenir(perturbation):
        nombre = alertes.notifier(perturbation)
        if nombre:
            messages.info(request, f"{nombre} usager(s) abonné(s) prévenu(s).")

    return _formulaire(request, PerturbationForm, None, 'Déclarer une perturbation', 'transports:perturbations',
                       apres=prevenir)


@admin_requis
def perturbation_edit(request, pk):
    perturbation = get_object_or_404(Perturbation, pk=pk)
    return _formulaire(request, PerturbationForm, perturbation, 'Modifier la perturbation', 'transports:perturbations')


@admin_requis
def perturbation_delete(request, pk):
    return _suppression(request, get_object_or_404(Perturbation, pk=pk), 'transports:perturbations')


@admin_requis
@require_POST
def perturbation_cloturer(request, pk):
    perturbation = get_object_or_404(Perturbation, pk=pk)
    maintenant = timezone.now()
    if perturbation.etat(maintenant) == 'En cours':
        perturbation.fin = maintenant
        perturbation.save(update_fields=['fin'])
        nombre = alertes.notifier(perturbation, levee=True)
        messages.success(request, "Perturbation levée : le réseau est de nouveau utilisé normalement."
                         + (f" {nombre} usager(s) prévenu(s)." if nombre else ""))
    return redirect('transports:perturbations')


@login_required
def trajet_delete(request, pk):
    qs = TrajetHistorique.objects.all()
    if not est_admin(request.user):
        qs = qs.filter(user=request.user)
    return _suppression(request, get_object_or_404(qs, pk=pk), 'transports:historique')


# Outils métier

def itineraire(request):
    form = ItineraireForm(request.GET or None)
    resultat = marche = trace = None
    if form.is_valid():
        origine = form.points[form.cleaned_data['depart']]
        destination = form.points[form.cleaned_data['arrivee']]
        quand = form.cleaned_data.get('quand') or timezone.now().replace(second=0, microsecond=0)
        preference = form.cleaned_data.get('preference') or 'rapide'
        if form.cleaned_data.get('mode') == 'arrivee':
            resultat = reseau.itineraire_arrivee(origine, destination, quand, preference,
                                                 form.cleaned_data.get('marge') or 0)
        else:
            resultat = reseau.itineraire(origine, destination, quand, preference)
        marche = reseau.marche_directe(origine, destination)
        if resultat:
            trace = [{
                'points': e['points'],
                'couleur': e['ligne'].couleur if e['ligne'] else None,
                'de': e['de'].nom,
                'a': e['a'].nom,
            } for e in resultat['etapes']]
            _memoriser(request, origine, destination, resultat)
    return render(request, 'transports/itineraire.html', {
        'form': form,
        'resultat': resultat,
        'marche': marche,
        'trace': trace,
        'calcule': form.is_bound and form.is_valid(),
        'marche_max': reseau.MARCHE_MAX_M,
        'perturbations': reseau.perturbations_actives() if not form.is_bound else None,
    })


def _memoriser(request, origine, destination, resultat):
    if not request.user.is_authenticated:
        return
    TrajetHistorique.objects.create(
        user=request.user,
        depart_nom=origine.nom, depart_latitude=origine.latitude, depart_longitude=origine.longitude,
        arrivee_nom=destination.nom, arrivee_latitude=destination.latitude, arrivee_longitude=destination.longitude,
        arrivee_lieu=destination if not isinstance(destination, Station) else None,
        distance_km=round(sum(e['metres'] for e in resultat['etapes']) / 1000, 2),
        duree_minutes=resultat['duree_minutes'],
        mode_choisi='Itinéraire réseau',
        cout_estime_tnd=resultat['cout_tnd'],
    )


def departs(request):
    form = DepartsForm(request.GET or None)
    tableaux = avis = None
    instant = timezone.now()
    if form.is_valid():
        instant = form.cleaned_data.get('quand') or instant
        tableaux, avis = reseau.tableau_departs(form.cleaned_data['station'], instant)
    station = form.cleaned_data['station'] if form.is_valid() else None
    return render(request, 'transports/departs.html', {
        'form': form, 'tableaux': tableaux, 'alertes': avis, 'instant': instant,
        'suivie': _suivi(request.user, station=station) if station else None, 'station': station,
    })


def perturbations(request):
    form = FiltrePerturbations(request.GET)
    form.is_valid()
    c = form.cleaned_data
    maintenant = timezone.now()
    qs = Perturbation.objects.select_related('ligne', 'station__ligne', 'auteur')
    qs = _rechercher(qs, c.get('q'), ['motif', 'ligne__code', 'ligne__nom', 'station__nom'])
    if c.get('type'):
        qs = qs.filter(type=c['type'])
    if c.get('ligne'):
        qs = qs.filter(Q(ligne=c['ligne']) | Q(station__ligne=c['ligne']))
    en_cours = Q(debut__lte=maintenant) & (Q(fin__isnull=True) | Q(fin__gt=maintenant))
    if c.get('etat') == 'en_cours':
        qs = qs.filter(en_cours)
    elif c.get('etat') == 'a_venir':
        qs = qs.filter(debut__gt=maintenant)
    elif c.get('etat') == 'terminee':
        qs = qs.filter(fin__lte=maintenant)
    admin = est_admin(request.user)

    def actions(p):
        if not admin:
            return []
        liste = _actions(request, 'perturbation', p)
        if p.etat(maintenant) == 'En cours':
            liste.insert(0, ('Lever la perturbation', reverse('transports:perturbation_cloturer', args=[p.pk]), 'check'))
        return liste

    def date(valeur):
        return f'{timezone.localtime(valeur):%d/%m/%Y %H:%M}' if valeur else 'Indéterminée'

    return _liste(
        request, qs=_trier(qs, form), form=form, titre='Perturbations', fichier='perturbations',
        colonnes=[
            ('Type', 16, lambda p: p.get_type_display()),
            ('Concerne', 22, lambda p: p.concerne()),
            ('Début', 16, lambda p: date(p.debut)),
            ('Fin', 16, lambda p: date(p.fin)),
            ('Retard', 9, lambda p: f'{p.retard_minutes} min' if p.type == 'RETARD' else '-'),
            ('État', 10, lambda p: p.etat(maintenant)),
            ('Motif', 30, lambda p: p.motif),
        ],
        actions=actions if admin else None,
        creation=('Déclarer une perturbation', reverse('transports:perturbation_create')) if admin else None,
        actions_post={'Lever la perturbation'},
    )


def ligne_analyse(request, pk):
    ligne = get_object_or_404(Ligne.objects.select_related('moyen_transport'), pk=pk)
    analyse = reseau.analyse_ligne(ligne)
    carte = {
        'trace': analyse['profil']['points'] or [[s.latitude, s.longitude] for s in analyse['profil']['arrets']],
        'couleur': ligne.couleur,
        'stations': [{'nom': s.nom, 'lat': s.latitude, 'lng': s.longitude} for s in analyse['profil']['arrets']],
    }
    return render(request, 'transports/ligne_analyse.html', {
        'ligne': ligne, 'analyse': analyse, 'carte': carte, 'admin': est_admin(request.user),
        'suivie': _suivi(request.user, ligne=ligne),
        'perturbations': [p for p in reseau.perturbations_actives()
                          if p.ligne_id == ligne.pk or (p.station_id and p.station.ligne_id == ligne.pk)],
    })


@admin_requis
@require_POST
def ligne_reordonner(request, pk):
    ligne = get_object_or_404(Ligne, pk=pk)
    if not ligne.points_trace():
        messages.error(request, "Cette ligne n'a pas de tracé : dessinez-le d'abord.")
    else:
        nombre = reseau.reordonner_stations(ligne)
        messages.success(request, f"{nombre} station(s) renumérotée(s) selon le tracé.")
    return redirect('transports:ligne_analyse', pk=ligne.pk)


def _rayon(valeur):
    try:
        return min(max(int(valeur), 100), 5000)
    except (TypeError, ValueError):
        return reseau.RAYON_DESSERTE_M


@admin_requis
def couverture(request):
    rayon = _rayon(request.GET.get('rayon'))
    bilan = reseau.couverture(rayon)
    return render(request, 'transports/couverture.html', {
        'rayon': rayon,
        'bilan': bilan,
        'propositions': reseau.propositions_stations(bilan['non_desservis'], rayon),
        'manquantes': reseau.dessertes_manquantes(rayon),
        'anomalies': reseau.anomalies(),
    })


@admin_requis
@require_POST
def generer_dessertes(request):
    rayon = _rayon(request.POST.get('rayon'))
    nombre = reseau.generer_dessertes(rayon)
    messages.success(request, f"{nombre} desserte(s) ajoutée(s) pour un rayon de {rayon} m.")
    return redirect(f"{reverse('transports:couverture')}?rayon={rayon}")


@admin_requis
def statistiques(request):
    return render(request, 'transports/statistiques.html', {'stats': reseau.statistiques_demande()})


# Alertes

def _suivi(user, ligne=None, station=None):
    if not user.is_authenticated:
        return False
    return Abonnement.objects.filter(user=user, ligne=ligne, station=station).exists()


def _retour_sur(request, defaut):
    suivant = request.POST.get('suivant', '')
    return suivant if url_has_allowed_host_and_scheme(suivant, {request.get_host()}) else defaut


@login_required
@require_POST
def suivre(request):
    ligne = Ligne.objects.filter(pk=request.POST.get('ligne') or None).first()
    station = Station.objects.filter(pk=request.POST.get('station') or None).first()
    if bool(ligne) == bool(station):
        messages.error(request, "Choisissez une ligne ou une station à suivre.")
    else:
        _, cree = Abonnement.objects.get_or_create(user=request.user, ligne=ligne, station=station)
        if cree:
            messages.success(request, f"Vous serez prévenu des perturbations sur {ligne or station.nom}.")
    return redirect(_retour_sur(request, reverse('transports:mes_alertes')))


@login_required
@require_POST
def ne_plus_suivre(request, pk):
    Abonnement.objects.filter(pk=pk, user=request.user).delete()
    messages.success(request, "Abonnement supprimé.")
    return redirect(_retour_sur(request, reverse('transports:mes_alertes')))


@login_required
def mes_alertes(request):
    abonnements = list(Abonnement.objects.filter(user=request.user).select_related('ligne', 'station__ligne'))
    lignes = {a.ligne_id for a in abonnements if a.ligne_id} | {a.station.ligne_id for a in abonnements
                                                                if a.station_id and a.station.ligne_id}
    stations = {a.station_id for a in abonnements if a.station_id}
    maintenant = timezone.now()
    en_cours = [p for p in Perturbation.objects.filter(Q(fin__isnull=True) | Q(fin__gt=maintenant))
                .select_related('ligne', 'station__ligne').order_by('debut')
                if p.ligne_id in lignes or p.station_id in stations
                or (p.station_id and p.station.ligne_id in lignes)]
    return render(request, 'transports/mes_alertes.html', {
        'abonnements': abonnements,
        'perturbations': en_cours,
        'maintenant': maintenant,
        'lignes': Ligne.objects.order_by('code'),
    })


# Accessibilité et simulation

def accessibilite(request):
    form = AccessibiliteForm(request.GET or None)
    resultat = carte = None
    if form.is_valid():
        origine = form.points[form.cleaned_data['depart']]
        quand = form.cleaned_data.get('quand') or timezone.now().replace(second=0, microsecond=0)
        budget = form.cleaned_data['budget']
        resultat = reseau.accessibilite(origine, quand, budget)
        bandes = [b for b in reseau.BANDES_ACCESSIBILITE if b <= budget]
        for groupe in ('stations', 'lieux'):
            for element in resultat[groupe]:
                element['bande'] = next(b for b in bandes if element['minutes'] <= b)
        resultat['par_bande'] = [(b, sum(1 for l in resultat['lieux'] if l['bande'] == b)) for b in bandes]
        resultat['quand'] = quand
        resultat['budget'] = budget
        vitesse_m_min = reseau.VITESSE_MARCHE_KMH * 1000 / 60 / reseau.DETOUR_PIETON
        carte = {
            'origine': {'nom': origine.nom, 'lat': origine.latitude, 'lng': origine.longitude,
                        'rayon': min(budget * vitesse_m_min, reseau.MARCHE_MAX_M * 2)},
            'stations': [{
                'nom': s['station'].nom, 'lat': s['station'].latitude, 'lng': s['station'].longitude,
                'minutes': s['minutes'], 'bande': s['bande'],
                # Zone atteignable à pied depuis la station avec le temps restant
                'rayon': min((budget - s['minutes']) * vitesse_m_min, reseau.MARCHE_MAX_M),
            } for s in resultat['stations']],
            'lieux': [{
                'nom': l['lieu'].nom, 'lat': l['lieu'].latitude, 'lng': l['lieu'].longitude,
                'minutes': l['minutes'], 'bande': l['bande'],
            } for l in resultat['lieux']],
            'bandes': bandes,
        }
    return render(request, 'transports/accessibilite.html', {'form': form, 'resultat': resultat, 'carte': carte})


def _moment_de_reference():
    """Prochain jour ouvré à 8 h, en heure de pointe."""
    jour = timezone.localdate() + timedelta(days=1)
    while jour.weekday() >= 5:
        jour += timedelta(days=1)
    return timezone.make_aware(datetime.combine(jour, time(8, 0)))


@admin_requis
def simulation_vue(request):
    form = SimulationForm(request.GET or None, initial={'quand': _moment_de_reference(), 'rayon': reseau.RAYON_DESSERTE_M})
    resultat = None
    if form.is_valid():
        resultat = simulation.simuler(form.cleaned_data, form.cleaned_data['quand'], form.cleaned_data['rayon'])
        resultat['pointe'] = est_pointe(form.cleaned_data['quand'])
    groupes = [
        ('Moment et périmètre', ['quand', 'rayon']),
        ('Changer une fréquence', ['ligne_frequence', 'frequence_pointe', 'frequence_creuse']),
        ('Supprimer une station', ['station_fermee']),
        ('Ajouter une station', ['nouvelle_ligne', 'nouvelle_nom', 'nouvelle_latitude', 'nouvelle_longitude']),
    ]
    return render(request, 'transports/simulation.html', {
        'form': form,
        'groupes': [(titre, [form[nom] for nom in noms]) for titre, noms in groupes],
        'resultat': resultat,
        'stations_carte': [{'nom': s.nom, 'lat': s.latitude, 'lng': s.longitude,
                            'couleur': s.ligne.couleur if s.ligne else '#64748b'}
                           for s in Station.objects.select_related('ligne')],
    })
