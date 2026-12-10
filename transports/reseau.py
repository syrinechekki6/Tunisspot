"""Règles métier du réseau de transport : itinéraire avec correspondances, horaires
et perturbations, dessertes, couverture, implantation de stations, analyse des lignes
et demande des usagers."""
import heapq
import math
from datetime import timedelta
from itertools import count

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from spots.models import Lieu
from . import horaires, routage, trace
from .models import Ligne, LieuStation, MoyenTransport, Perturbation, Station, TrajetHistorique
from .views import calculate_distance

VITESSE_MARCHE_KMH = 4.5
MARCHE_MAX_M = 1500        # marche acceptée pour rejoindre ou quitter une station
CORRESPONDANCE_MAX_M = 600
ATTENTE_MIN = 5            # attente forfaitaire quand aucune heure de départ n'est donnée
ATTENTE_MAX_H = 1          # au-delà, la ligne est considérée hors service
ARRET_MIN = 1
VITESSE_DEFAUT_KMH = 30.0
RAYON_DESSERTE_M = 1000
CO2_VOITURE_G_KM = 193     # voiture particulière, un seul occupant
DETOUR_ROUTIER = 1.3       # distance routière moyenne / distance à vol d'oiseau
DETOUR_PIETON = 1.25       # idem à pied, pour estimer les marches avant leur tracé réel
BATTEMENT_TERMINUS_MIN = 5
INTERSTATION_MIN_M = 400
INTERSTATION_MAX_M = 2000
ECART_TRACE_MAX_M = 150

DEPART, ARRIVEE = 'depart', 'arrivee'
ALLER, RETOUR = 'aller', 'retour'

PREFERENCES = (
    ('rapide', 'Le plus rapide'),
    ('correspondances', 'Le moins de correspondances'),
    ('marche', 'Le moins de marche'),
)
PENALITE_CORRESPONDANCE_MIN = 20
FACTEUR_MARCHE = 3
# À temps égal, on préfère marcher moins et monter moins souvent
PENALITE_MONTEE_MIN = 1
FACTEUR_MARCHE_RAPIDE = 1.1


BANDES_ACCESSIBILITE = (15, 30, 45, 60)
RECHERCHE_ARRIVEE_MAX_MIN = 180


class Point:
    """Position quelconque (adresse, coordonnées d'un historique) utilisable comme origine ou destination."""

    def __init__(self, latitude, longitude, nom=''):
        self.latitude, self.longitude, self.nom = latitude, longitude, nom


def distance_m(a, b):
    return int(round(calculate_distance(a.latitude, a.longitude, b.latitude, b.longitude) * 1000))


def temps_marche(metres):
    return max(1, round(metres / (VITESSE_MARCHE_KMH * 1000 / 60))) if metres else 0


def marche_estimee(metres):
    """Temps de marche à partir d'une distance à vol d'oiseau, détours des rues compris."""
    return temps_marche(metres * DETOUR_PIETON)


def profil_ligne(ligne, arrets):
    """Position de chaque station sur la ligne : abscisse (m) et temps depuis le premier terminus (min).

    Avec un tracé, les distances sont mesurées le long des voies ; sinon à vol d'oiseau.
    """
    arrets = sorted(arrets, key=lambda s: (s.ordre, s.pk))
    points = ligne.points_trace()
    vitesse = ligne.moyen_transport.vitesse_moyenne_kmh or VITESSE_DEFAUT_KMH
    abscisses, ecarts = [], []
    for i, s in enumerate(arrets):
        if points:
            abscisse, ecart = trace.projeter(points, s.latitude, s.longitude)
        else:
            abscisse = abscisses[-1] + distance_m(arrets[i - 1], s) if i else 0.0
            ecart = 0.0
        abscisses.append(abscisse)
        ecarts.append(ecart)

    metres, minutes = [0], [0.0]
    for i in range(1, len(arrets)):
        m = abs(abscisses[i] - abscisses[i - 1]) or distance_m(arrets[i - 1], arrets[i])
        metres.append(int(round(m)))
        minutes.append(minutes[-1] + m / 1000 / vitesse * 60 + ARRET_MIN)
    return {'ligne': ligne, 'arrets': arrets, 'abscisses': abscisses, 'ecarts': ecarts,
            'interstations': metres, 'minutes': minutes, 'points': points}


def decalage(profil, index, sens):
    """Minutes entre le terminus de départ (selon le sens) et la station."""
    return profil['minutes'][index] if sens == ALLER else profil['minutes'][-1] - profil['minutes'][index]


def perturbations_actives(instant=None):
    instant = instant or timezone.now()
    return (Perturbation.objects.filter(debut__lte=instant)
            .filter(Q(fin__isnull=True) | Q(fin__gt=instant))
            .select_related('ligne', 'station'))


def _effets(perturbations):
    fermees, interrompues, retards = set(), set(), {}
    for p in perturbations:
        if p.type == 'FERMETURE' and p.station_id:
            fermees.add(p.station_id)
        elif p.type == 'INTERRUPTION' and p.ligne_id:
            interrompues.add(p.ligne_id)
        elif p.type == 'RETARD' and p.ligne_id:
            retards[p.ligne_id] = max(retards.get(p.ligne_id, 0), p.retard_minutes)
    return fermees, interrompues, retards


def _reseau(fermees=(), interrompues=()):
    """Profils des lignes en service et arcs du graphe.

    Arc : (voisin, minutes, mètres, ligne, sens). Une ligne à None désigne une marche.
    """
    stations = [s for s in Station.objects.select_related('ligne__moyen_transport') if s.pk not in fermees]
    par_ligne = {}
    for s in stations:
        if s.ligne and s.ligne_id not in interrompues:
            par_ligne.setdefault(s.ligne_id, []).append(s)
    profils = {pk: profil_ligne(arrets[0].ligne, arrets) for pk, arrets in par_ligne.items()}

    arcs = {s.pk: [] for s in stations}
    positions = {}
    for pk, profil in profils.items():
        arrets = profil['arrets']
        for i, s in enumerate(arrets):
            positions[(pk, s.pk)] = i
        for i in range(1, len(arrets)):
            a, b = arrets[i - 1], arrets[i]
            minutes = profil['minutes'][i] - profil['minutes'][i - 1]
            metres = profil['interstations'][i]
            arcs[a.pk].append((b.pk, minutes, metres, profil['ligne'], ALLER))
            arcs[b.pk].append((a.pk, minutes, metres, profil['ligne'], RETOUR))

    for i, a in enumerate(stations):
        for b in stations[i + 1:]:
            if a.ligne_id == b.ligne_id and a.ligne_id:
                continue
            metres = distance_m(a, b)
            if metres <= CORRESPONDANCE_MAX_M:
                minutes = marche_estimee(metres)
                arcs[a.pk].append((b.pk, minutes, metres, None, None))
                arcs[b.pk].append((a.pk, minutes, metres, None, None))
    return stations, arcs, profils, positions


def _fonction_attente(depart, retards, profils, positions):
    """Attente (min) avant le prochain passage d'une ligne, retard compris ; None si hors service."""
    def attente(ligne, station_pk, sens, ecoule):
        retard = retards.get(ligne.pk, 0)
        if depart is None:
            return ATTENTE_MIN + retard
        profil = profils[ligne.pk]
        instant = depart + timedelta(minutes=ecoule)
        passage = horaires.prochain_passage(ligne, decalage(profil, positions[(ligne.pk, station_pk)], sens),
                                            instant, ATTENTE_MAX_H)
        if passage is None:
            return None
        return (passage - instant).total_seconds() / 60 + retard
    return attente


def itineraire(origine, destination, depart=None, preference='rapide', rues=True):
    """Meilleur trajet (Dijkstra) entre deux points ayant latitude et longitude.

    Avec `depart` (datetime), l'attente à chaque montée est calculée sur les horaires
    de la ligne et les lignes dont le service est terminé sont ignorées ; sans heure,
    une attente forfaitaire est appliquée. Les perturbations en cours à l'heure du
    départ sont prises en compte. Retourne None si aucune station ne permet le trajet.
    Avec `rues=False`, les marches restent estimées (calculs en série, simulation).
    """
    perturbations = list(perturbations_actives(depart))
    fermees, interrompues, retards = _effets(perturbations)
    stations, arcs, profils, positions = _reseau(fermees, interrompues)
    arcs[DEPART] = []
    arrivees = {}
    for s in stations:
        d = distance_m(origine, s)
        if d <= MARCHE_MAX_M:
            arcs[DEPART].append((s.pk, marche_estimee(d), d, None, None))
        d = distance_m(s, destination)
        if d <= MARCHE_MAX_M:
            arrivees[s.pk] = (ARRIVEE, marche_estimee(d), d, None, None)

    attente = _fonction_attente(depart, retards, profils, positions)
    numero = count()
    # État : (point, (ligne, sens) en cours, au moins une ligne déjà empruntée)
    initial = (DEPART, None, False)
    # Entrée : (coût, n°, état, temps écoulé, nombre de montées, chemin)
    file = [(0.0, next(numero), initial, 0.0, 0, [])]
    meilleurs = {initial: 0.0}
    while file:
        cout, _, etat, ecoule, montees, chemin = heapq.heappop(file)
        noeud, courant, a_roule = etat
        if noeud == ARRIVEE:
            return _resume(origine, destination, stations, profils, positions, chemin, depart,
                           retards, perturbations, rues)
        if cout > meilleurs[etat]:
            continue
        sorties = list(arcs.get(noeud, []))
        # On ne termine le trajet qu'après avoir réellement pris une ligne
        if noeud in arrivees and a_roule:
            sorties.append(arrivees[noeud])
        for voisin, minutes, metres, ligne, sens in sorties:
            cle = (ligne.pk, sens) if ligne else None
            surcout = 0.0
            nouvelles_montees = montees
            if ligne and cle != courant:
                # Pas de demi-tour sur la même ligne
                if courant and courant[0] == ligne.pk:
                    continue
                delai = attente(ligne, noeud, sens, ecoule)
                if delai is None:
                    continue
                minutes += delai
                nouvelles_montees += 1
                surcout = PENALITE_MONTEE_MIN
                if preference == 'correspondances' and montees:
                    surcout += PENALITE_CORRESPONDANCE_MIN
            if ligne is None:
                facteur = FACTEUR_MARCHE if preference == 'marche' else FACTEUR_MARCHE_RAPIDE
                surcout = minutes * (facteur - 1)
            total = cout + minutes + surcout
            suivant = (voisin, cle, a_roule or ligne is not None)
            if total < meilleurs.get(suivant, float('inf')):
                meilleurs[suivant] = total
                heapq.heappush(file, (total, next(numero), suivant, ecoule + minutes, nouvelles_montees,
                                      chemin + [(noeud, (voisin, metres, ligne, sens))]))
    return None


def _resume(origine, destination, stations, profils, positions, chemin, depart, retards, perturbations, rues=True):
    noms = {s.pk: s for s in stations}
    noms[DEPART], noms[ARRIVEE] = origine, destination

    etapes = []
    for source, (cible, metres, ligne, sens) in chemin:
        if ligne is None and metres == 0:
            continue
        precedente = etapes[-1] if etapes else None
        if precedente and precedente['ligne'] == ligne and precedente['sens'] == sens:
            precedente['a'] = noms[cible]
            precedente['metres'] += metres
            precedente['arrets'] += 1
        else:
            etapes.append({'ligne': ligne, 'sens': sens, 'de': noms[source], 'a': noms[cible],
                           'metres': metres, 'arrets': 1})

    for e in etapes:
        de, a = e['de'], e['a']
        if e['ligne']:
            profil = profils[e['ligne'].pk]
            i, j = positions[(e['ligne'].pk, de.pk)], positions[(e['ligne'].pk, a.pk)]
            e['minutes_trajet'] = abs(profil['minutes'][j] - profil['minutes'][i])
            e['direction'] = profil['arrets'][-1 if e['sens'] == ALLER else 0]
            if profil['points']:
                e['points'] = trace.extraire(profil['points'], profil['abscisses'][i], profil['abscisses'][j])
            else:
                pas = 1 if j > i else -1
                e['points'] = [[s.latitude, s.longitude] for s in profil['arrets'][i:j + pas:pas]]
        else:
            rue = routage.trajet_pieton(de, a) if rues else None
            e['par_les_rues'] = rue is not None
            if rue:
                e['metres'] = rue['metres']
                e['points'] = rue['points']
                e['minutes_trajet'] = temps_marche(e['metres'])
            else:
                e['points'] = [[de.latitude, de.longitude], [a.latitude, a.longitude]]
                e['minutes_trajet'] = marche_estimee(e['metres'])

    if not _minuter(etapes, depart, retards, profils, positions):
        return None

    cout = co2 = 0.0
    for e in etapes:
        e['minutes'] = round(e['minutes_trajet'] + e.get('attente', 0))
        if e['ligne']:
            moyen = e['ligne'].moyen_transport
            cout += moyen.tarif_base_tnd + e['metres'] / 1000 * moyen.tarif_km_tnd
            co2 += e['metres'] / 1000 * moyen.co2_g_km

    lignes_utilisees = {e['ligne'].pk for e in etapes if e['ligne']}
    duree = sum(e['minutes_trajet'] + e.get('attente', 0) for e in etapes)
    return {
        'etapes': etapes,
        'duree_minutes': round(duree),
        'depart': depart,
        'arrivee': depart + timedelta(minutes=duree) if depart else None,
        'cout_tnd': round(cout, 3),
        'correspondances': max(0, sum(1 for e in etapes if e['ligne']) - 1),
        'marche_metres': sum(e['metres'] for e in etapes if not e['ligne']),
        'co2_g': round(co2),
        'co2_voiture_g': round(distance_m(origine, destination) * DETOUR_ROUTIER / 1000 * CO2_VOITURE_G_KM),
        'alertes': [p for p in perturbations if p.ligne_id in lignes_utilisees and p.type == 'RETARD'],
        'contournees': [p for p in perturbations if p.type != 'RETARD'],
    }


def _minuter(etapes, depart, retards, profils, positions):
    """Horaires de chaque étape, recalculés après le tracé réel des marches.

    Retourne False si une correspondance n'est plus assurée (service terminé).
    """
    instant = depart
    for e in etapes:
        if e['ligne']:
            retard = retards.get(e['ligne'].pk, 0)
            if depart is None:
                e['attente'] = ATTENTE_MIN + retard
            else:
                profil = profils[e['ligne'].pk]
                position = positions[(e['ligne'].pk, e['de'].pk)]
                passage = horaires.prochain_passage(e['ligne'], decalage(profil, position, e['sens']), instant,
                                                    ATTENTE_MAX_H)
                if passage is None:
                    return False
                e['attente'] = (passage - instant).total_seconds() / 60 + retard
            e['retard'] = retard
        if instant is not None:
            instant += timedelta(minutes=e.get('attente', 0))
            e['heure_depart'] = instant
            instant += timedelta(minutes=e['minutes_trajet'])
            e['heure_arrivee'] = instant
    return True


def itineraire_arrivee(origine, destination, arrivee, preference='rapide', marge=0):
    """Départ le plus tardif permettant d'arriver avant `arrivee` moins `marge` minutes.

    L'heure d'arrivée croît avec l'heure de départ (on peut toujours attendre le passage
    suivant) : on cherche d'abord un départ qui convient en reculant par demi-heures,
    puis on affine à la minute par dichotomie. Les marches sont tracées une seule fois,
    sur le trajet retenu.
    """
    objectif = arrivee - timedelta(minutes=marge)

    def convient(minutes_avant):
        r = itineraire(origine, destination, objectif - timedelta(minutes=minutes_avant), preference, rues=False)
        return r is not None and r['arrivee'] <= objectif

    # `haut` : minutes d'avance qui suffisent ; `bas` : minutes d'avance qui ne suffisent pas
    haut = next((m for m in range(0, RECHERCHE_ARRIVEE_MAX_MIN + 1, 30) if convient(m)), None)
    if haut is None:
        return None
    if haut:
        bas = haut - 30
        while haut - bas > 1:
            milieu = (bas + haut) // 2
            if convient(milieu):
                haut = milieu
            else:
                bas = milieu
    resultat = itineraire(origine, destination, objectif - timedelta(minutes=haut), preference)
    if resultat is None or resultat['arrivee'] > objectif:
        # Le tracé réel d'une marche a pu l'allonger : on part un peu plus tôt
        resultat = itineraire(origine, destination, objectif - timedelta(minutes=haut + 5), preference)
    if resultat:
        resultat['objectif'] = arrivee
        resultat['marge'] = marge
    return resultat


def accessibilite(origine, depart, budget=60):
    """Temps minimal (min) pour atteindre chaque station et chaque lieu actif depuis `origine`,
    à pied et en transport, avec les horaires et les perturbations à l'heure du départ."""
    perturbations = list(perturbations_actives(depart))
    fermees, interrompues, retards = _effets(perturbations)
    stations, arcs, profils, positions = _reseau(fermees, interrompues)
    attente = _fonction_attente(depart, retards, profils, positions)
    par_pk = {s.pk: s for s in stations}

    numero = count()
    file, meilleurs, au_plus_tot = [], {}, {}
    for s in stations:
        d = distance_m(origine, s)
        if d <= MARCHE_MAX_M:
            minutes = marche_estimee(d)
            heapq.heappush(file, (minutes, next(numero), s.pk, None))
    while file:
        temps, _, noeud, courant = heapq.heappop(file)
        if temps > budget or meilleurs.get((noeud, courant), float('inf')) <= temps:
            continue
        meilleurs[(noeud, courant)] = temps
        au_plus_tot[noeud] = min(au_plus_tot.get(noeud, temps), temps)
        for voisin, minutes, _, ligne, sens in arcs[noeud]:
            cle = (ligne.pk, sens) if ligne else None
            if ligne and cle != courant:
                if courant and courant[0] == ligne.pk:
                    continue
                delai = attente(ligne, noeud, sens, temps)
                if delai is None:
                    continue
                minutes += delai
            heapq.heappush(file, (temps + minutes, next(numero), voisin, cle))

    lieux = []
    for lieu in Lieu.objects.filter(statut='ACTIF').select_related('categorie', 'quartier'):
        direct = distance_m(origine, lieu)
        meilleur, via = (marche_estimee(direct), None) if direct <= MARCHE_MAX_M * 2 else (float('inf'), None)
        for pk, t in au_plus_tot.items():
            d = distance_m(par_pk[pk], lieu)
            if d <= MARCHE_MAX_M and t + marche_estimee(d) < meilleur:
                meilleur, via = t + marche_estimee(d), par_pk[pk]
        if meilleur <= budget:
            lieux.append({'lieu': lieu, 'minutes': round(meilleur), 'via': via})
    lieux.sort(key=lambda l: (l['minutes'], l['lieu'].nom))
    return {
        'stations': sorted(({'station': par_pk[pk], 'minutes': round(t)} for pk, t in au_plus_tot.items()),
                           key=lambda s: s['minutes']),
        'lieux': lieux,
        'total_lieux': Lieu.objects.filter(statut='ACTIF').count(),
        'perturbations': perturbations,
    }


def tableau_departs(station, instant, nombre=4):
    """Prochains passages à une station dans chaque sens, et aux stations en correspondance."""
    perturbations = list(perturbations_actives(instant))
    fermees, interrompues, retards = _effets(perturbations)
    proches = [station] + sorted(
        (s for s in Station.objects.select_related('ligne__moyen_transport').exclude(pk=station.pk)
         if s.ligne_id and s.ligne_id != station.ligne_id and distance_m(station, s) <= CORRESPONDANCE_MAX_M),
        key=lambda s: distance_m(station, s))

    tableaux = []
    for s in proches:
        if not s.ligne:
            continue
        profil = profil_ligne(s.ligne, list(s.ligne.stations.all()))
        index = next(i for i, a in enumerate(profil['arrets']) if a.pk == s.pk)
        retard = retards.get(s.ligne_id, 0)
        sens_liste = []
        for sens, terminus_index in ((ALLER, -1), (RETOUR, 0)):
            terminus = profil['arrets'][terminus_index]
            if terminus.pk == s.pk:
                continue
            prochains = horaires.passages(s.ligne, decalage(profil, index, sens), instant - timedelta(minutes=retard),
                                          nombre)
            sens_liste.append({
                'direction': terminus,
                'passages': [p + timedelta(minutes=retard) for p in prochains],
            })
        tableaux.append({
            'station': s,
            'ligne': s.ligne,
            'marche_m': distance_m(station, s) if s.pk != station.pk else 0,
            'sens': sens_liste,
            'fermee': s.pk in fermees,
            'interrompue': s.ligne_id in interrompues,
            'retard': retard,
            'pointe': horaires.est_pointe(instant),
        })
    concernees = {s.pk for s in proches}
    lignes = {s.ligne_id for s in proches}
    alertes = [p for p in perturbations if p.station_id in concernees or p.ligne_id in lignes]
    return tableaux, alertes


def analyse_ligne(ligne):
    """Indicateurs d'exploitation d'une ligne : longueur, temps de parcours, espacement
    des stations, offre journalière et nombre de rames nécessaires."""
    profil = profil_ligne(ligne, list(ligne.stations.all()))
    arrets = profil['arrets']
    lignes = []
    for i, s in enumerate(arrets):
        alertes = []
        if i and profil['interstations'][i] < INTERSTATION_MIN_M:
            alertes.append(f"Trop proche de la précédente ({profil['interstations'][i]} m)")
        if i and profil['interstations'][i] > INTERSTATION_MAX_M:
            alertes.append(f"Éloignée de la précédente ({profil['interstations'][i]} m)")
        if profil['points'] and profil['ecarts'][i] > ECART_TRACE_MAX_M:
            alertes.append(f"À {round(profil['ecarts'][i])} m du tracé")
        lignes.append({
            'station': s,
            'km': round(profil['abscisses'][i] / 1000, 2),
            'interstation': profil['interstations'][i] if i else None,
            'minutes': round(profil['minutes'][i]),
            'alertes': alertes,
        })

    if len(arrets) < 2:
        return {'profil': profil, 'lignes': lignes, 'exploitable': False, 'desordre': False}

    longueur = profil['abscisses'][-1] - profil['abscisses'][0]
    longueur = abs(longueur) or sum(profil['interstations'])
    directe = distance_m(arrets[0], arrets[-1])
    parcours = profil['minutes'][-1]
    cycle = 2 * (parcours + BATTEMENT_TERMINUS_MIN)
    departs = horaires.departs_terminus(ligne, timezone.localdate())
    abscisses = profil['abscisses']
    desordre = bool(profil['points']) and abscisses != sorted(abscisses) and abscisses != sorted(abscisses, reverse=True)
    interstations = profil['interstations'][1:]
    return {
        'profil': profil,
        'lignes': lignes,
        'exploitable': True,
        'desordre': desordre,
        'longueur_km': round(longueur / 1000, 2),
        'directe_km': round(directe / 1000, 2),
        'sinuosite': round(longueur / directe, 2) if directe else None,
        'parcours_min': round(parcours),
        'vitesse_commerciale': round(longueur / 1000 / (parcours / 60), 1) if parcours else None,
        'interstation_moyenne': round(sum(interstations) / len(interstations)),
        'interstation_min': min(interstations),
        'interstation_max': max(interstations),
        'departs_jour': len(departs),
        'premier': departs[0] if departs else None,
        'dernier': departs[-1] if departs else None,
        'rames_pointe': math.ceil(cycle / max(1, ligne.frequence_pointe_min)),
        'rames_creuse': math.ceil(cycle / max(1, ligne.frequence_creuse_min)),
        'km_jour': round(2 * len(departs) * longueur / 1000),
        'avec_trace': bool(profil['points']),
    }


def reordonner_stations(ligne):
    """Renumérote les stations d'une ligne dans l'ordre où le tracé les rencontre."""
    points = ligne.points_trace()
    if not points:
        return 0
    arrets = sorted(ligne.stations.all(), key=lambda s: trace.projeter(points, s.latitude, s.longitude)[0])
    modifiees = 0
    for rang, s in enumerate(arrets, start=1):
        if s.ordre != rang:
            Station.objects.filter(pk=s.pk).update(ordre=rang)
            modifiees += 1
    return modifiees


def marche_directe(origine, destination):
    metres = distance_m(origine, destination)
    return {'metres': metres, 'minutes': marche_estimee(metres)}


def station_la_plus_proche(point, stations):
    if not stations:
        return None, None
    return min(((s, distance_m(point, s)) for s in stations), key=lambda couple: couple[1])


def dessertes_manquantes(rayon):
    """Couples (lieu, station, mètres) à moins de `rayon` qui ne sont pas encore enregistrés."""
    existantes = set(LieuStation.objects.values_list('lieu_id', 'station_id'))
    stations = list(Station.objects.all())
    resultat = []
    for lieu in Lieu.objects.filter(statut='ACTIF').order_by('nom'):
        for station in stations:
            if (lieu.pk, station.pk) in existantes:
                continue
            metres = distance_m(lieu, station)
            if metres <= rayon:
                resultat.append((lieu, station, metres))
    return resultat


def generer_dessertes(rayon):
    nouvelles = dessertes_manquantes(rayon)
    for lieu, station, metres in nouvelles:
        LieuStation.objects.get_or_create(
            lieu=lieu, station=station,
            defaults={'distance_metres': metres, 'temps_marche_minutes': temps_marche(metres)},
        )
    return len(nouvelles)


def couverture(rayon):
    """Part des lieux actifs situés à moins de `rayon` mètres d'une station."""
    stations = list(Station.objects.all())
    quartiers, non_desservis, total, desservis = {}, [], 0, 0
    for lieu in Lieu.objects.filter(statut='ACTIF').select_related('quartier').order_by('nom'):
        station, metres = station_la_plus_proche(lieu, stations)
        couvert = metres is not None and metres <= rayon
        nom = lieu.quartier.nom if lieu.quartier else 'Sans quartier'
        ligne = quartiers.setdefault(nom, {'quartier': nom, 'total': 0, 'desservis': 0})
        ligne['total'] += 1
        total += 1
        if couvert:
            ligne['desservis'] += 1
            desservis += 1
        else:
            non_desservis.append({'lieu': lieu, 'station': station, 'metres': metres})
    for ligne in quartiers.values():
        ligne['taux'] = round(ligne['desservis'] * 100 / ligne['total'])
    return {
        'total': total,
        'desservis': desservis,
        'taux': round(desservis * 100 / total) if total else 0,
        'quartiers': sorted(quartiers.values(), key=lambda q: (q['taux'], q['quartier'])),
        'non_desservis': sorted(non_desservis, key=lambda n: n['metres'] or 0, reverse=True),
    }


def propositions_stations(non_desservis, rayon, nombre=3):
    """Emplacements candidats pour de nouvelles stations (couverture gloutonne).

    Chaque lieu non desservi pèse 1, plus le nombre de recherches de trajet vers lui.
    """
    demande = dict(
        TrajetHistorique.objects.filter(arrivee_lieu__isnull=False)
        .values_list('arrivee_lieu').annotate(n=Count('pk')).order_by()
    )
    restants = [n['lieu'] for n in non_desservis]
    propositions = []
    while restants and len(propositions) < nombre:
        def groupe(candidat):
            return [l for l in restants if distance_m(candidat, l) <= rayon]

        candidat = max(restants, key=lambda c: sum(1 + demande.get(l.pk, 0) for l in groupe(c)))
        couverts = groupe(candidat)
        propositions.append({
            'lieu': candidat,
            'latitude': candidat.latitude,
            'longitude': candidat.longitude,
            'couverts': couverts,
            'recherches': sum(demande.get(l.pk, 0) for l in couverts),
        })
        restants = [l for l in restants if l not in couverts]
    return propositions


def anomalies():
    """Incohérences de saisie qui faussent le calcul d'itinéraire."""
    alertes = []
    for ligne in Ligne.objects.prefetch_related('stations'):
        arrets = list(ligne.stations.all())
        if len(arrets) < 2:
            alertes.append(f"Ligne {ligne.code} : moins de deux stations, aucun trajet possible sur cette ligne.")
        ordres = [s.ordre for s in arrets]
        doublons = sorted({o for o in ordres if ordres.count(o) > 1})
        if doublons:
            alertes.append(f"Ligne {ligne.code} : plusieurs stations portent la position {', '.join(map(str, doublons))}.")
        points = ligne.points_trace()
        if points and len(arrets) > 1:
            abscisses = [trace.projeter(points, s.latitude, s.longitude)[0]
                         for s in sorted(arrets, key=lambda s: (s.ordre, s.pk))]
            if abscisses != sorted(abscisses) and abscisses != sorted(abscisses, reverse=True):
                alertes.append(f"Ligne {ligne.code} : l'ordre des stations ne suit pas le tracé.")

    stations = list(Station.objects.select_related('ligne'))
    for s in stations:
        if not s.ligne:
            alertes.append(f"Station {s.nom} : aucune ligne associée.")
    for i, a in enumerate(stations):
        for b in stations[i + 1:]:
            if a.ligne_id == b.ligne_id and a.nom.strip().lower() == b.nom.strip().lower():
                alertes.append(f"Station {a.nom} : saisie en double sur la même ligne.")
    return alertes


def statistiques_demande(rayon=RAYON_DESSERTE_M):
    trajets = TrajetHistorique.objects.all()
    globales = trajets.aggregate(n=Count('pk'), distance=Avg('distance_km'), total_km=Sum('distance_km'))
    stations = list(Station.objects.all())

    destinations = list(
        trajets.values('arrivee_nom', 'arrivee_latitude', 'arrivee_longitude')
        .annotate(n=Count('pk')).order_by('-n', 'arrivee_nom')
    )
    non_couvertes = 0
    for d in destinations:
        d['desservie'] = any(
            calculate_distance(d['arrivee_latitude'], d['arrivee_longitude'], s.latitude, s.longitude) * 1000 <= rayon
            for s in stations
        )
        if not d['desservie']:
            non_couvertes += d['n']

    return {
        'total': globales['n'],
        'distance_moyenne': round(globales['distance'] or 0, 2),
        'distance_totale': round(globales['total_km'] or 0, 1),
        'part_non_desservie': round(non_couvertes * 100 / globales['n']) if globales['n'] else 0,
        'destinations': destinations[:10],
        'par_mois': trajets.annotate(mois=TruncMonth('date_recherche')).values('mois')
                           .annotate(n=Count('pk')).order_by('mois'),
        'reseau': [
            ('Moyens de transport', MoyenTransport.objects.count()),
            ('Lignes', Ligne.objects.count()),
            ('Stations', len(stations)),
            ('Dessertes enregistrées', LieuStation.objects.count()),
        ],
    }
