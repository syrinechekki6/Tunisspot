"""Simulation d'un scénario d'exploitation sans modifier le réseau.

Le scénario est appliqué dans une transaction annulée à la fin : tous les calculs
du réseau (couverture, analyse des lignes, itinéraires) s'exécutent sur l'état
modifié, puis la base revient exactement à son état initial.
"""
from django.db import transaction
from django.db.models import Count

from . import reseau
from .models import Ligne, Station, TrajetHistorique

TRAJETS_MAX = 40


def echantillon_trajets(nombre=TRAJETS_MAX):
    """Couples origine-destination les plus recherchés par les usagers."""
    couples = (TrajetHistorique.objects
               .values('depart_nom', 'depart_latitude', 'depart_longitude',
                       'arrivee_nom', 'arrivee_latitude', 'arrivee_longitude')
               .annotate(n=Count('pk')).order_by('-n', 'arrivee_nom')[:nombre])
    return [{
        'origine': reseau.Point(c['depart_latitude'], c['depart_longitude'], c['depart_nom']),
        'destination': reseau.Point(c['arrivee_latitude'], c['arrivee_longitude'], c['arrivee_nom']),
        'recherches': c['n'],
    } for c in couples]


def _mesurer(trajets, instant, rayon):
    bilan = reseau.couverture(rayon)
    lignes = {}
    for ligne in Ligne.objects.select_related('moyen_transport'):
        analyse = reseau.analyse_ligne(ligne)
        if analyse['exploitable']:
            lignes[ligne.code] = analyse
    durees = []
    for t in trajets:
        r = reseau.itineraire(t['origine'], t['destination'], instant, rues=False)
        a_pied = reseau.marche_directe(t['origine'], t['destination'])['minutes']
        durees.append(min(r['duree_minutes'], a_pied) if r else a_pied)
    poids = sum(t['recherches'] for t in trajets)
    return {
        'taux': bilan['taux'],
        'desservis': bilan['desservis'],
        'stations': Station.objects.count(),
        'rames_pointe': sum(a['rames_pointe'] for a in lignes.values()),
        'km_jour': sum(a['km_jour'] for a in lignes.values()),
        'lignes': {code: (a['parcours_min'], a['rames_pointe'], a['departs_jour']) for code, a in lignes.items()},
        'durees': durees,
        # Moyenne pondérée par le nombre de recherches : un trajet fréquent compte davantage
        'duree_moyenne': round(sum(d * t['recherches'] for d, t in zip(durees, trajets)) / poids, 1) if poids else None,
    }


def _inserer_station(nom, ligne, latitude, longitude):
    station = Station(nom=nom, type=_type_ligne(ligne), ligne=ligne, latitude=latitude, longitude=longitude)
    arrets = list(ligne.stations.order_by('ordre', 'pk'))
    if ligne.points_trace():
        station.ordre = 0
        station.save()
        reseau.reordonner_stations(ligne)
        return station
    # Sans tracé : position qui allonge le moins la ligne
    if len(arrets) < 2:
        rang = len(arrets)
    else:
        def allongement(i):
            if i == 0:
                return reseau.distance_m(station, arrets[0])
            if i == len(arrets):
                return reseau.distance_m(arrets[-1], station)
            a, b = arrets[i - 1], arrets[i]
            return reseau.distance_m(a, station) + reseau.distance_m(station, b) - reseau.distance_m(a, b)
        rang = min(range(len(arrets) + 1), key=allongement)
    for i, s in enumerate(arrets):
        Station.objects.filter(pk=s.pk).update(ordre=i + 1 if i < rang else i + 2)
    station.ordre = rang + 1
    station.save()
    return station


def _type_ligne(ligne):
    existante = ligne.stations.first()
    return existante.type if existante else 'BUS'


def appliquer(scenario):
    """Modifie la base selon le scénario (à n'appeler que dans une transaction annulée)."""
    if scenario.get('ligne_frequence'):
        champs = {}
        if scenario.get('frequence_pointe'):
            champs['frequence_pointe_min'] = scenario['frequence_pointe']
        if scenario.get('frequence_creuse'):
            champs['frequence_creuse_min'] = scenario['frequence_creuse']
        Ligne.objects.filter(pk=scenario['ligne_frequence'].pk).update(**champs)
    if scenario.get('station_fermee'):
        Station.objects.filter(pk=scenario['station_fermee'].pk).delete()
    if scenario.get('nouvelle_ligne'):
        _inserer_station(scenario['nouvelle_nom'], Ligne.objects.get(pk=scenario['nouvelle_ligne'].pk),
                         scenario['nouvelle_latitude'], scenario['nouvelle_longitude'])


def _indicateur(libelle, avant, apres, unite, hausse_favorable):
    """`hausse_favorable` : True si une hausse est une amélioration, False si c'est une baisse, None si neutre."""
    ecart = round(apres - avant, 1) if avant is not None and apres is not None else None
    tendance = ''
    if ecart and hausse_favorable is not None:
        tendance = 'mieux' if (ecart > 0) == hausse_favorable else 'moins bien'
    return {'libelle': libelle, 'avant': avant, 'apres': apres, 'unite': unite, 'ecart': ecart, 'tendance': tendance}


def simuler(scenario, instant, rayon=reseau.RAYON_DESSERTE_M):
    trajets = echantillon_trajets()
    actuel = _mesurer(trajets, instant, rayon)
    with transaction.atomic():
        appliquer(scenario)
        projete = _mesurer(trajets, instant, rayon)
        transaction.set_rollback(True)

    indicateurs = [
        ('Lieux desservis', actuel['desservis'], projete['desservis'], '', True),
        ('Taux de couverture', actuel['taux'], projete['taux'], '%', True),
        ('Stations', actuel['stations'], projete['stations'], '', None),
        ('Rames nécessaires en pointe', actuel['rames_pointe'], projete['rames_pointe'], '', False),
        ('Kilomètres commerciaux par jour', actuel['km_jour'], projete['km_jour'], 'km', False),
        ('Temps moyen des trajets recherchés', actuel['duree_moyenne'], projete['duree_moyenne'], 'min', False),
    ]
    lignes = []
    for code in sorted(set(actuel['lignes']) | set(projete['lignes'])):
        avant, apres = actuel['lignes'].get(code), projete['lignes'].get(code)
        if avant != apres:
            lignes.append({'code': code, 'avant': avant, 'apres': apres})
    variations = sorted(
        ({'trajet': t, 'avant': a, 'apres': b, 'ecart': b - a}
         for t, a, b in zip(trajets, actuel['durees'], projete['durees']) if a != b),
        key=lambda v: v['ecart'])
    return {
        'indicateurs': [_indicateur(*i) for i in indicateurs],
        'lignes': lignes,
        'variations': variations,
        'nombre_trajets': len(trajets),
    }
