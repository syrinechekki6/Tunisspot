"""Services IA pour le module Gestion5 (Itinéraires & Planning de sorties).

1. IA-1 : Optimiseur TSPTW (TSP avec fenêtres temporelles, plus proche voisin pondéré + 2-opt).
2. IA-2 : Détecteur d'anomalies de planning + substitution par similarité cosinus TF-IDF (scikit-learn).
3. IA-3 : Assistant conversationnel & générateur contextuel (RAG local + users.ia_gouts + météo Open-Meteo avec repli local).
"""
import datetime
import json
import re
import urllib.request
from functools import lru_cache

from django.utils import timezone
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from spots.models import Lieu, Quartier
from transports.views import calculate_distance
from users import ia_gouts

VITESSES_MODE = {
    'PIED': 4.5,
    'TGM': 28.0,
    'TAXI': 35.0,
    'VOITURE': 38.0,
    'MIXTE': 22.0,
}


def _estimer_cout_transport(distance_km, mode_transport):
    if mode_transport == 'PIED':
        return 0.0
    if mode_transport == 'TGM':
        return round(0.7 + distance_km * 0.08, 2)
    if mode_transport == 'TAXI':
        return round(0.9 + distance_km * 0.65, 2)
    if mode_transport == 'VOITURE':
        return round(distance_km * 0.30, 2)
    return round(0.4 + distance_km * 0.15, 2)


def _parse_horaires(horaires_str):
    """Extrait (ouverture_min, fermeture_min) depuis une chaîne comme '08:00 - 23:00'."""
    if not horaires_str:
        return 480, 1380  # 08:00 - 23:00
    txt = horaires_str.lower()
    if '24h' in txt or '24/24' in txt:
        return 0, 1440
    matches = re.findall(r'(\d{1,2})\s*[h:]\s*(\d{0,2})', txt)
    if len(matches) >= 2:
        h1, m1 = int(matches[0][0]), int(matches[0][1] or 0)
        h2, m2 = int(matches[1][0]), int(matches[1][1] or 0)
        open_m = min(23, h1) * 60 + min(59, m1)
        close_m = min(23, h2) * 60 + min(59, m2)
        if close_m <= open_m:
            close_m = 1440  # après minuit
        return open_m, close_m
    return 480, 1380


def _moment_prefere(lieu):
    """Plage horaire logique (en minutes) selon la catégorie et les attributs du lieu."""
    slug = lieu.categorie.slug if lieu.categorie else ''
    if slug == 'cafes':
        return 540, 720  # 09:00 - 12:00
    if slug == 'restaurants':
        return 750, 900  # 12:30 - 15:00
    if slug == 'rooftops' or lieu.vue_mer:
        return 1020, 1320  # 17:00 - 22:00
    if slug in ('culture', 'activites'):
        return 600, 1020  # 10:00 - 17:00
    return 540, 1260


def _minutes_to_time(minutes):
    minutes = int(max(0, min(23 * 60 + 59, minutes)))
    return datetime.time(hour=minutes // 60, minute=minutes % 60)


def _time_to_minutes(t):
    if not t:
        return None
    return t.hour * 60 + t.minute


def _user_affinity_map(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    try:
        recos = ia_gouts.recommander(user, limite=60)
        return {r['lieu'].id: float(r.get('score', 0)) / 100.0 for r in recos}
    except Exception:
        return {}


# =====================================================================
# IA-1 : OPTIMISEUR INTELLIGENT D'ORDRE DES ÉTAPES (TSPTW)
# =====================================================================

def _eval_permutation(perm, lieux, dist_matrix, speed_kmh, start_min, affinity_map):
    """Évalue une permutation d'indices selon temps de trajet, fenêtres horaires et moment logique."""
    cur_t = start_min
    total_travel = 0.0
    total_dist = 0.0
    penalty = 0.0
    prev_idx = None

    for pos, idx in enumerate(perm):
        lieu = lieux[idx]
        if prev_idx is not None:
            d = dist_matrix[prev_idx][idx]
            travel = max(2.0, (d / speed_kmh) * 60.0)
            total_dist += d
            total_travel += travel
            cur_t += travel

        open_m, close_m = _parse_horaires(lieu.horaires)
        visit_m = 60
        if cur_t < open_m:
            penalty += (open_m - cur_t) * 1.5
            cur_t = open_m
        if cur_t + visit_m > close_m:
            penalty += (cur_t + visit_m - close_m) * 3.0

        m_start, m_end = _moment_prefere(lieu)
        if cur_t < m_start:
            penalty += (m_start - cur_t) * 0.25
        elif cur_t > m_end:
            penalty += (cur_t - m_end) * 0.25

        # Bonus léger pour placer les lieux préférés tôt dans un circuit cohérent
        aff = affinity_map.get(lieu.id, 0.0)
        penalty -= aff * (len(perm) - pos) * 1.5

        cur_t += visit_m
        prev_idx = idx

    return total_travel + penalty, total_travel, total_dist


def optimiser_itineraire_tsptw(itineraire, user=None, start_time_str='09:30'):
    """Réordonne les étapes par heuristique TSPTW (plus proche voisin pondéré + 2-opt)."""
    etapes = list(itineraire.etapes.select_related('lieu', 'lieu__categorie', 'lieu__quartier').order_by('ordre', 'id'))
    if len(etapes) < 2:
        return {'optimized': False, 'reason': "Au moins 2 étapes sont nécessaires pour optimiser le parcours."}

    h_s, m_s = [int(x) for x in start_time_str.split(':')]
    start_min = h_s * 60 + m_s
    speed = VITESSES_MODE.get(itineraire.mode_transport, 22.0)
    lieux = [e.lieu for e in etapes]
    n = len(etapes)
    affinity_map = _user_affinity_scores = _user_affinity_map(user)

    dist_matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                dist_matrix[i][j] = calculate_distance(
                    lieux[i].latitude, lieux[i].longitude,
                    lieux[j].latitude, lieux[j].longitude,
                )

    initial_perm = list(range(n))
    _, before_travel, before_dist = _eval_permutation(
        initial_perm, lieux, dist_matrix, speed, start_min, affinity_map
    )

    # 1. Construction gloutonne pondérée (meilleur point de départ matinal + plus proche voisin)
    best_perm = initial_perm[:]
    best_cost, best_travel, best_dist = _eval_permutation(
        best_perm, lieux, dist_matrix, speed, start_min, affinity_map
    )

    for start_idx in range(n):
        unvisited = set(range(n)) - {start_idx}
        perm = [start_idx]
        cur_t = start_min + (etapes[start_idx].duree_visite or 60)
        while unvisited:
            last = perm[-1]
            def step_score(cand):
                d = dist_matrix[last][cand]
                tr = (d / speed) * 60.0
                arr = cur_t + tr
                m_start, m_end = _moment_prefere(lieux[cand])
                moment_pen = 0.0 if m_start <= arr <= m_end else min(abs(arr - m_start), abs(arr - m_end)) * 0.3
                return tr + moment_pen - affinity_map.get(lieux[cand].id, 0.0) * 5.0
            nxt = min(unvisited, key=step_score)
            perm.append(nxt)
            unvisited.remove(nxt)
            cur_t += (dist_matrix[last][nxt] / speed) * 60.0 + (etapes[nxt].duree_visite or 60)

        c, tr, ds = _eval_permutation(perm, lieux, dist_matrix, speed, start_min, affinity_map)
        if c < best_cost:
            best_cost, best_travel, best_dist, best_perm = c, tr, ds, perm

    # 2. Amélioration locale 2-opt
    improved = True
    while improved:
        improved = False
        for i in range(n - 1):
            for j in range(i + 1, n):
                cand = best_perm[:i] + list(reversed(best_perm[i:j + 1])) + best_perm[j + 1:]
                c, tr, ds = _eval_permutation(cand, lieux, dist_matrix, speed, start_min, affinity_map)
                if c + 1e-6 < best_cost:
                    best_cost, best_travel, best_dist, best_perm = c, tr, ds, cand
                    improved = True

    # Application en base
    cur_t = start_min
    total_minutes = 0
    prev_lieu = None
    for new_ordre, idx in enumerate(best_perm, start=1):
        etape = etapes[idx]
        if prev_lieu is None:
            dist = 0.0
            duree_tr = 0
        else:
            dist = calculate_distance(
                prev_lieu.latitude, prev_lieu.longitude,
                etape.lieu.latitude, etape.lieu.longitude,
            )
            duree_tr = max(2, int((dist / speed) * 60))
            cur_t += duree_tr

        etape.ordre = new_ordre
        etape.distance = dist
        etape.duree_trajet = duree_tr
        etape.heure_arrivee = _minutes_to_time(cur_t)
        etape.save(update_fields=['ordre', 'distance', 'duree_trajet', 'heure_arrivee'])

        visite = etape.duree_visite or 60
        cur_t += visite
        total_minutes += visite + duree_tr
        prev_lieu = etape.lieu

    itineraire.duree_totale = total_minutes
    itineraire.save(update_fields=['duree_totale'])

    return {
        'optimized': True,
        'before_travel_min': round(before_travel),
        'after_travel_min': round(best_travel),
        'saved_min': max(0, round(before_travel - best_travel)),
        'before_distance_km': round(before_dist, 2),
        'after_distance_km': round(best_dist, 2),
        'steps_count': n,
    }


# =====================================================================
# IA-2 : DÉTECTEUR D'ANOMALIES & ASSISTANT DE COHÉRENCE (TF-IDF)
# =====================================================================

def _trouver_substitut_tfidf(lieu_cible, excluded_ids, max_prix=None, different_category=False):
    """Trouve un lieu substitut réel via TF-IDF + similarité cosinus."""
    qs = Lieu.objects.filter(statut='ACTIF').select_related('categorie', 'quartier').exclude(id__in=excluded_ids)
    if max_prix is not None:
        qs = qs.filter(prix_moyen__lt=max_prix)
    if different_category and lieu_cible.categorie_id:
        qs = qs.exclude(categorie_id=lieu_cible.categorie_id)
    candidats = list(qs)
    if not candidats:
        return None

    def doc(l):
        q = l.quartier.nom if l.quartier else ''
        c = l.categorie.libelle if l.categorie else ''
        tags = ' '.join(t for t, cond in [
            ('terrasse', l.terrasse), ('vue_mer', l.vue_mer), ('romantique', l.ambiance_romantique),
            ('famille', l.ambiance_famille), ('halal', l.halal), ('wifi', l.wifi), ('pepite', l.est_pepite_locale)
        ] if cond)
        return f"{l.nom} {c} {q} {tags} {l.description or ''}"

    corpus = [doc(lieu_cible)] + [doc(c) for c in candidats]
    vec = TfidfVectorizer(ngram_range=(1, 2))
    mat = vec.fit_transform(corpus)
    sims = cosine_similarity(mat[0:1], mat[1:]).flatten()
    best_idx = int(sims.argmax())
    return candidats[best_idx]


def diagnostiquer_itineraire(itineraire):
    """Analyse l'itinéraire et retourne anomalies, score de cohérence (0-100) et corrections."""
    etapes = list(itineraire.etapes.select_related('lieu', 'lieu__categorie', 'lieu__quartier').order_by('ordre', 'id'))
    anomalies = []
    penalties = 0
    excluded_ids = [e.lieu_id for e in etapes]

    cout_lieux = sum(float(e.lieu.prix_moyen or 0) for e in etapes)
    cout_transport = sum(_estimer_cout_transport(e.distance or 0, e.mode_transport) for e in etapes)
    budget_estime = round(cout_lieux + cout_transport, 2)

    prev_end_min = None
    prev_lieu = None
    prev_cat_id = None

    for e in etapes:
        # 1. Trajet irréaliste (ex: à pied > 2.5 km ou durée trop faible vs Haversine)
        if prev_lieu is not None:
            dist_reelle = calculate_distance(prev_lieu.latitude, prev_lieu.longitude, e.lieu.latitude, e.lieu.longitude)
            vitesse = VITESSES_MODE.get(e.mode_transport, 22.0)
            duree_attendue = max(2, int((dist_reelle / vitesse) * 60))
            if e.mode_transport == 'PIED' and dist_reelle > 2.5:
                penalties += 15
                anomalies.append({
                    'severity': 'medium',
                    'type': 'TRAJET_LONG_PIED',
                    'etape_id': e.id,
                    'message': f"Étape {e.ordre} ({e.lieu.nom}) : {dist_reelle} km à pied (~{duree_attendue} min), fatigant.",
                    'fix_action': 'switch_mode',
                    'fix_label': 'Passer en Taxi/VTC',
                    'substitute_id': None,
                })
            elif e.duree_trajet < duree_attendue * 0.5 and dist_reelle > 1.0:
                penalties += 12
                anomalies.append({
                    'severity': 'medium',
                    'type': 'TRAJET_IRREALISTE',
                    'etape_id': e.id,
                    'message': f"Étape {e.ordre} : durée de trajet ({e.duree_trajet} min) irréaliste pour {dist_reelle} km.",
                    'fix_action': 'recalc_times',
                    'fix_label': 'Recalculer les trajets',
                    'substitute_id': None,
                })

        # 2. Chevauchement horaire et horaires d'ouverture
        cur_start = _time_to_minutes(e.heure_arrivee)
        if cur_start is not None:
            if prev_end_min is not None and prev_end_min + (e.duree_trajet or 0) > cur_start:
                penalties += 20
                anomalies.append({
                    'severity': 'high',
                    'type': 'CHEVAUCHEMENT_HORAIRE',
                    'etape_id': e.id,
                    'message': f"Étape {e.ordre} ({e.lieu.nom}) : arrivée à {e.heure_arrivee.strftime('%H:%M')} avant la fin du trajet précédent.",
                    'fix_action': 'shift_times',
                    'fix_label': 'Décaler les horaires automatiquement',
                    'substitute_id': None,
                })

            open_m, close_m = _parse_horaires(e.lieu.horaires)
            if cur_start < open_m or (cur_start + (e.duree_visite or 60)) > close_m:
                penalties += 20
                anomalies.append({
                    'severity': 'high',
                    'type': 'LIEU_FERME',
                    'etape_id': e.id,
                    'message': f"Étape {e.ordre} ({e.lieu.nom}) : horaire prévu hors ouverture ({e.lieu.horaires}).",
                    'fix_action': 'optimize',
                    'fix_label': 'Optimiser l\'ordre & horaires (IA)',
                    'substitute_id': None,
                })
            prev_end_min = cur_start + (e.duree_visite or 60)
        elif prev_end_min is not None:
            prev_end_min += (e.duree_trajet or 0) + (e.duree_visite or 60)

        # 3. Redondance de catégorie consécutive
        if prev_cat_id is not None and e.lieu.categorie_id == prev_cat_id:
            penalties += 10
            sub = _trouver_substitut_tfidf(e.lieu, excluded_ids, different_category=True)
            anomalies.append({
                'severity': 'low',
                'type': 'REDONDANCE_CATEGORIE',
                'etape_id': e.id,
                'message': f"Étape {e.ordre} ({e.lieu.nom}) : même catégorie ({e.lieu.categorie.libelle}) que l'étape précédente.",
                'fix_action': 'substitute' if sub else None,
                'fix_label': f"Remplacer par {sub.nom}" if sub else None,
                'substitute_id': sub.id if sub else None,
            })

        prev_lieu = e.lieu
        prev_cat_id = e.lieu.categorie_id

    # 4. Dépassement de budget
    if itineraire.budget and budget_estime > float(itineraire.budget):
        penalties += 20
        most_expensive = max(etapes, key=lambda x: float(x.lieu.prix_moyen or 0)) if etapes else None
        sub = None
        if most_expensive:
            sub = _trouver_substitut_tfidf(most_expensive.lieu, excluded_ids, max_prix=most_expensive.lieu.prix_moyen)
        anomalies.append({
            'severity': 'high',
            'type': 'DEPASSEMENT_BUDGET',
            'etape_id': most_expensive.id if most_expensive else None,
            'message': f"Budget estimé ({budget_estime} DT) supérieur au budget prévu ({itineraire.budget} DT).",
            'fix_action': 'substitute' if sub else None,
            'fix_label': f"Remplacer {most_expensive.lieu.nom} par {sub.nom} ({sub.prix_moyen} DT)" if (sub and most_expensive) else None,
            'substitute_id': sub.id if sub else None,
        })

    score_coherence = max(0, min(100, 100 - penalties))
    return {
        'score_coherence': score_coherence,
        'score_risque': 100 - score_coherence,
        'budget_estime': budget_estime,
        'cout_lieux': round(cout_lieux, 2),
        'cout_transport': round(cout_transport, 2),
        'anomalies': anomalies,
    }


def appliquer_correction_ia(itineraire, fix_action, etape_id=None, substitute_id=None, user=None):
    """Applique une correction automatique proposée par l'assistant IA."""
    if fix_action == 'optimize':
        optimiser_itineraire_tsptw(itineraire, user=user)
        return "Itinéraire réoptimisé automatiquement."

    etapes = list(itineraire.etapes.select_related('lieu').order_by('ordre', 'id'))
    if fix_action == 'switch_mode' and etape_id:
        etape = next((e for e in etapes if e.id == int(etape_id)), None)
        if etape:
            etape.mode_transport = 'TAXI'
            etape.duree_trajet = max(3, int(((etape.distance or 1.0) / VITESSES_MODE['TAXI']) * 60))
            etape.save(update_fields=['mode_transport', 'duree_trajet'])
            return f"Mode de transport de l'étape {etape.ordre} passé en Taxi/VTC."

    if fix_action == 'substitute' and etape_id and substitute_id:
        etape = next((e for e in etapes if e.id == int(etape_id)), None)
        nouveau_lieu = Lieu.objects.filter(pk=substitute_id, statut='ACTIF').first()
        if etape and nouveau_lieu:
            ancien = etape.lieu.nom
            etape.lieu = nouveau_lieu
            etape.save(update_fields=['lieu'])
            return f"Étape {etape.ordre} remplacée : '{ancien}' → '{nouveau_lieu.nom}'."

    if fix_action in ('shift_times', 'recalc_times'):
        cur_t = 570  # 09:30
        prev = None
        total = 0
        for e in etapes:
            if prev is None:
                e.distance = 0.0
                e.duree_trajet = 0
            else:
                d = calculate_distance(prev.latitude, prev.longitude, e.lieu.latitude, e.lieu.longitude)
                v = VITESSES_MODE.get(e.mode_transport, 22.0)
                e.distance = d
                e.duree_trajet = max(2, int((d / v) * 60))
                cur_t += e.duree_trajet
            e.heure_arrivee = _minutes_to_time(cur_t)
            e.save(update_fields=['distance', 'duree_trajet', 'heure_arrivee'])
            cur_t += (e.duree_visite or 60)
            total += (e.duree_visite or 60) + (e.duree_trajet or 0)
            prev = e.lieu
        itineraire.duree_totale = total
        itineraire.save(update_fields=['duree_totale'])
        return "Horaires et trajets recalculés séquentiellement."

    return "Aucune modification appliquée."


# =====================================================================
# IA-3 : ASSISTANT CONVERSATIONNEL & GÉNÉRATEUR RAG + MÉTÉO/HEURE
# =====================================================================

def _meteo_tunis(use_live=True):
    """Récupère la météo actuelle de Tunis (Open-Meteo gratuit) avec repli local."""
    if use_live:
        try:
            url = 'https://api.open-meteo.com/v1/forecast?latitude=36.8065&longitude=10.1815&current_weather=true'
            req = urllib.request.Request(url, headers={'User-Agent': 'TunisSpot/1.0'})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                cw = data.get('current_weather', {})
                temp = float(cw.get('temperature', 22.0))
                wcode = int(cw.get('weathercode', 0))
                is_rain = wcode >= 51
                label = "Pluie / Averses" if is_rain else ("Chaud & Ensoleillé" if temp >= 28 else "Temps agréable")
                return {'temp_c': temp, 'is_rain': is_rain, 'label': label, 'source': 'open-meteo'}
        except Exception:
            pass

    # Repli local selon la saison et l'heure à Tunis
    mois = timezone.localtime().month
    temp_saison = 31.0 if mois in (6, 7, 8) else (16.0 if mois in (12, 1, 2) else 22.0)
    return {'temp_c': temp_saison, 'is_rain': False, 'label': 'Ensoleillé (estimation locale)', 'source': 'local_fallback'}


def generer_itineraire_rag(prompt_texte, user=None, use_live_weather=True):
    """Génère un itinéraire réel sans hallucination via NLP (ia_gouts) + RAG TF-IDF + météo/heure."""
    prompt_clean = (prompt_texte or '').strip()
    weather = _meteo_tunis(use_live=use_live_weather)

    # 1. Extraction d'intentions NLP (users/ia_gouts.py : TF-IDF + LogisticRegression)
    intents = ia_gouts.analyser_texte(prompt_clean) if prompt_clean else {}
    tags_detectes = list(intents.get('positives', []))
    budget_max = intents.get('budget_max')
    m_budget = re.search(r'(\d+(?:[.,]\d+)?)\s*(?:dt|tnd|dinars?)', prompt_clean.lower())
    if m_budget:
        budget_max = float(m_budget.group(1).replace(',', '.'))

    duree_type = 'JOURNEE'
    if any(w in prompt_clean.lower() for w in ['matin', 'matinee', 'matinée', 'petit-dej']):
        duree_type = 'MATIN'
    elif any(w in prompt_clean.lower() for w in ['apres-midi', 'après-midi', 'aprem', 'soir']):
        duree_type = 'APREM'

    # Détection de quartier dans le prompt
    quartiers = list(Quartier.objects.all())
    quartier_cible = None
    for q in quartiers:
        if q.nom.lower() in prompt_clean.lower():
            quartier_cible = q
            break

    spots_pool = list(Lieu.objects.filter(statut='ACTIF').select_related('categorie', 'quartier'))
    if not spots_pool:
        return None

    # 2. Scoring RAG par similarité cosinus TF-IDF + contexte météo/heure + profil utilisateur
    def spot_doc(l):
        q = l.quartier.nom if l.quartier else ''
        c = l.categorie.libelle if l.categorie else ''
        attrs = ' '.join(k for k, v in [
            ('terrasse', l.terrasse), ('vue mer', l.vue_mer), ('romantique', l.ambiance_romantique),
            ('famille', l.ambiance_famille), ('amis', l.ambiance_amis), ('halal', l.halal),
            ('vegetarien', l.vegetarien), ('climatisation', l.climatisation), ('wifi', l.wifi),
            ('calme', l.indice_foule == 'Faible'), ('pepite locale authentique', l.est_pepite_locale),
        ] if v)
        return f"{l.nom} {c} {q} {attrs} {l.description or ''}"

    query_text = f"{prompt_clean} {' '.join(tags_detectes)}"
    corpus = [query_text] + [spot_doc(s) for s in spots_pool]
    vec = TfidfVectorizer(ngram_range=(1, 2))
    mat = vec.fit_transform(corpus)
    sims = cosine_similarity(mat[0:1], mat[1:]).flatten()

    affinity_map = _user_affinity_map(user)
    scored = []
    for idx, s in enumerate(spots_pool):
        score = float(sims[idx]) * 100.0
        if quartier_cible and s.quartier_id == quartier_cible.id:
            score += 35.0
        if budget_max and (s.prix_moyen or 0) <= budget_max / 2.5:
            score += 15.0
        # Pondération météo
        if weather['is_rain'] and not s.terrasse:
            score += 12.0
        elif weather['temp_c'] >= 28 and s.climatisation:
            score += 12.0
        elif not weather['is_rain'] and (s.terrasse or s.vue_mer):
            score += 10.0
        score += float(s.note_moyenne or 4.0) * 3.0
        if s.est_pepite_locale:
            score += 6.0
        score += affinity_map.get(s.id, 0.0) * 15.0
        scored.append((score, s))

    scored.sort(key=lambda x: x[0], reverse=True)

    # 3. Assemblage diversifié (3 ou 4 étapes réelles)
    nb_etapes = 4 if duree_type == 'JOURNEE' else 3
    choisis = []
    cats_vues = set()
    for _, s in scored:
        if s.categorie_id not in cats_vues or len(choisis) >= len(scored) - 1:
            choisis.append(s)
            cats_vues.add(s.categorie_id)
        if len(choisis) == nb_etapes:
            break
    if len(choisis) < nb_etapes:
        for _, s in scored:
            if s not in choisis:
                choisis.append(s)
            if len(choisis) == nb_etapes:
                break

    # Tri logique par moment de la journée
    choisis.sort(key=lambda s: _moment_prefere(s)[0])

    heures = ['10:00', '12:30', '15:30', '18:30'] if duree_type != 'APREM' else ['14:30', '16:30', '19:00']
    steps = []
    prev = None
    total_dist = 0.0
    total_dur = 0
    total_budget = 0.0
    for i, s in enumerate(choisis):
        dist = 0.0 if prev is None else calculate_distance(prev.latitude, prev.longitude, s.latitude, s.longitude)
        mode = 'PIED' if dist <= 1.5 else ('TGM' if dist <= 6.0 else 'TAXI')
        duree_tr = 0 if prev is None else max(3, int((dist / VITESSES_MODE[mode]) * 60))
        visite = 60 if s.categorie.slug == 'cafes' else 90
        total_dist += dist
        total_dur += duree_tr + visite
        total_budget += float(s.prix_moyen or 0) + _estimer_cout_transport(dist, mode)
        steps.append({
            'ordre': i + 1,
            'moment': heures[i] if i < len(heures) else '19:30',
            'spot': s,
            'duree_min': visite,
            'duree_trajet': duree_tr,
            'distance_km': dist,
            'mode': mode,
            'action': f"Découverte {s.categorie.libelle.lower()} à {s.quartier.nom if s.quartier else 'Grand Tunis'}",
        })
        prev = s

    return {
        'weather': weather,
        'intents': intents,
        'quartier_cible': quartier_cible.nom if quartier_cible else None,
        'budget_cible': budget_max,
        'steps': steps,
        'total_budget': round(total_budget, 2),
        'total_distance_km': round(total_dist, 2),
        'total_duration_min': total_dur,
    }
