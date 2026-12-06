"""Profil de goûts et recommandations (A2). Tout est calculé localement : aucun texte n'est envoyé à un service externe.

1. Compréhension du texte : classifieur multi-étiquettes (TF-IDF + régression logistique) entraîné sur ia_corpus.
   Le budget, les quartiers et la négation sont, eux, repérés par des règles.
2. Recommandation par le contenu : les lieux sont comparés aux goûts déclarés et au profil appris à partir
   des favoris, avis, itinéraires et trajets (méthode de Rocchio, similarité cosinus).
"""
import math
import re
import unicodedata
from functools import lru_cache

from . import ia_corpus
from .models import Preference

SEUIL_CONFIANCE = 0.35  # choisi par validation croisée sur le corpus d'entraînement
SEUIL_MOT = 0.8
AFFINITE_MINIMALE = 25

LIBELLES = {
    'restaurants': 'Restaurants', 'cafes': 'Cafés', 'culture': 'Culture et patrimoine', 'rooftops': 'Rooftops',
    'activites': 'Activités', 'wifi': 'Wi-Fi', 'terrasse': 'Terrasse', 'parking': 'Parking', 'acces_pmr': 'Accès PMR',
    'vue_mer': 'Vue mer', 'climatisation': 'Climatisation', 'romantique': 'Romantique', 'famille': 'En famille',
    'amis': 'Entre amis', 'halal': 'Halal', 'vegetarien': 'Végétarien', 'calme': 'Calme', 'anime': 'Animé',
    'abordable': 'Prix abordables', 'haut_de_gamme': 'Haut de gamme', 'authentique': 'Pépite locale',
}
CATEGORIES = {'restaurants', 'cafes', 'culture', 'rooftops', 'activites'}
OPPOSES = {'anime': 'calme', 'calme': 'anime', 'haut_de_gamme': 'abordable', 'abordable': 'haut_de_gamme'}


class IAIndisponible(Exception):
    """scikit-learn n'est pas installé."""


def _normaliser(texte):
    texte = unicodedata.normalize('NFKD', texte.lower().replace('’', "'"))
    return ''.join(c for c in texte if not unicodedata.combining(c))


# ---------------------------------------------------------------------------
# 1. Du langage naturel aux préférences structurées
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _modele():
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.multiclass import OneVsRestClassifier
        from sklearn.pipeline import make_pipeline, make_union
        from sklearn.preprocessing import MultiLabelBinarizer
    except ImportError as erreur:
        raise IAIndisponible from erreur
    phrases, etiquettes = ia_corpus.charger(ia_corpus.ENTRAINEMENT)
    binariseur = MultiLabelBinarizer(classes=list(LIBELLES))
    modele = make_pipeline(
        make_union(
            TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True),
            TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True),
        ),
        OneVsRestClassifier(LogisticRegression(C=20, class_weight='balanced', max_iter=1000)),
    )
    modele.fit([_normaliser(p) for p in phrases], binariseur.fit_transform(etiquettes))
    return modele


def classer(propositions):
    """Pour chaque proposition, retourne {étiquette: confiance}.
    Le modèle lit la proposition entière, puis chaque mot isolément avec un seuil plus strict : dans une phrase longue,
    un critère secondaire (« des cafés calmes avec vue ») serait sinon noyé."""
    if not propositions:
        return []
    textes, origine = [], []
    for i, proposition in enumerate(map(_normaliser, propositions)):
        mots = [m for m in re.findall(r"[a-z-]+", proposition) if len(m) >= 4]
        textes += [proposition, *mots]
        origine += [(i, SEUIL_CONFIANCE)] + [(i, SEUIL_MOT)] * len(mots)
    resultats = [{} for _ in propositions]
    for (i, seuil), ligne in zip(origine, _modele().predict_proba(textes)):
        for code, p in zip(LIBELLES, ligne):
            if p >= seuil:
                resultats[i][code] = max(resultats[i].get(code, 0), float(p))
    return resultats


# « pas cher » est un souhait, pas une négation
_EXPRESSIONS = (
    (r"\b(pas|peu) (trop |tres )?(cher|chere|chers|cheres|couteux)\b", 'abordable'),
    (r"\bnot (too |very )?expensive\b", 'abordable'),
    (r"\bje (ne )?mange pas (de )?viande\b|\b(sans|pas de) viande\b", 'vegetarien'),
)
_NEGATION = re.compile(
    r"\b(pas|sans|jamais|aucun|aucune|ni|deteste|detester|evite|eviter|fuis|horreur|not|no|don't|dont|hate|avoid|without)\b")
_SEPARATEURS = re.compile(r"[.;!?\n]+|,|\b(?:mais|et|but|and|par contre|cependant|however)\b")
_BUDGET = re.compile(r"(\d{1,4})(?:[.,]\d+)?\s*(?:dt|tnd|dinars?)\b")


def _propositions(texte):
    """Découpe le texte en propositions [(texte, est_négative)]."""
    texte = _normaliser(texte)
    for motif, remplacement in _EXPRESSIONS:
        texte = re.sub(motif, remplacement, texte)
    resultat, negative = [], False
    for morceau in _SEPARATEURS.split(texte):
        morceau = morceau.strip()
        if len(morceau) < 3:
            continue
        suite = negative and re.match(r"(de|du|des|d'|ni|les?|la|l'|or)\b", morceau)  # « pas de bruit et de foule »
        negative = bool(_NEGATION.search(morceau) or suite)
        if negative:
            debut = _NEGATION.search(morceau)
            if debut and morceau[:debut.start()].strip() and not re.search(r"\b(ne|n'|j'ai|je|i|do)\b", morceau[:debut.start()]):
                resultat.append((morceau[:debut.start()].strip(), False))  # « un café calme sans musique »
                morceau = morceau[debut.start():]
            morceau = _NEGATION.sub(' ', morceau)
        resultat.append((morceau, negative))
    return resultat


def analyser_texte(texte):
    """Transforme une description libre en préférences structurées (JSON)."""
    from spots.models import Quartier

    if not (texte or '').strip():
        return {}
    normalise = _normaliser(texte)
    quartiers = [nom for nom in Quartier.objects.values_list('nom', flat=True)
                 if re.search(rf'\b{re.escape(_normaliser(nom))}\b', normalise)]
    a_classer = _BUDGET.sub(' ', normalise)
    for nom in quartiers:  # un nom de lieu n'est pas un goût
        a_classer = a_classer.replace(_normaliser(nom), ' ')
    propositions = _propositions(a_classer)
    aime, evite = {}, {}
    for (_, negative), etiquettes in zip(propositions, classer([p for p, _ in propositions])):
        for code, confiance in etiquettes.items():
            if negative and code in OPPOSES:
                cible, code = aime, OPPOSES[code]
            else:
                cible = evite if negative else aime
            cible[code] = max(cible.get(code, 0), round(confiance, 2))
    for code, oppose in (('calme', 'anime'), ('abordable', 'haut_de_gamme')):
        if code in aime and oppose in aime:  # contradiction : on garde l'envie la mieux comprise
            del aime[min(code, oppose, key=aime.get)]
    for code in set(aime) & set(evite):
        del (aime if aime[code] < evite[code] else evite)[code]
    montants = [int(m) for m in _BUDGET.findall(normalise)]
    return {
        'aime': aime, 'evite': evite,
        'budget': max(montants) if montants and max(montants) > 0 else None,
        'quartiers': quartiers,
    }


def profil_lisible(profil):
    profil = profil or {}

    def lister(cle):
        return [{'code': c, 'libelle': LIBELLES[c], 'confiance': round(100 * v)}
                for c, v in sorted(profil.get(cle, {}).items(), key=lambda x: -x[1]) if c in LIBELLES]
    return {'aime': lister('aime'), 'evite': lister('evite'),
            'budget': profil.get('budget'), 'quartiers': profil.get('quartiers', [])}


# ---------------------------------------------------------------------------
# 2. Recommandations
# ---------------------------------------------------------------------------

def _attributs(lieu):
    """Étiquettes vérifiées d'un lieu, dans le même vocabulaire que les goûts."""
    attributs = {a for a in ('wifi', 'terrasse', 'parking', 'acces_pmr', 'vue_mer', 'climatisation', 'halal', 'vegetarien')
                 if getattr(lieu, a)}
    attributs |= {a for a in ('romantique', 'famille', 'amis') if getattr(lieu, f'ambiance_{a}')}
    attributs |= {lieu.categorie.slug} & CATEGORIES
    conditions = {
        'calme': lieu.indice_foule == 'Faible', 'anime': lieu.indice_foule == 'Élevé',
        'abordable': lieu.fourchette_prix == '€', 'haut_de_gamme': lieu.fourchette_prix == '€€€',
        'authentique': lieu.est_pepite_locale,
    }
    return attributs | {code for code, vrai in conditions.items() if vrai}


def _gouts_declares(user):
    """Goûts issus du texte libre (IA) et du formulaire de préférences, sans les valeurs par défaut jamais modifiées."""
    preference = Preference.objects.filter(user=user).first()
    if preference is None:
        return {}, {}, None, []
    profil = preference.profil_ia or {}
    aime = {c: v for c, v in profil.get('aime', {}).items() if c in LIBELLES}
    budget = profil.get('budget')
    for champ in ('ambiances', 'regimes'):
        valeur = getattr(preference, champ)
        if valeur != Preference._meta.get_field(champ).default:
            for mot in valeur.split(','):
                code = _normaliser(mot).strip().replace(' ', '_')
                if code in LIBELLES:
                    aime[code] = 1.0
    if budget is None and preference.budget_max != Preference._meta.get_field('budget_max').default:
        budget = preference.budget_max
    evite = {c: v for c, v in profil.get('evite', {}).items() if c in LIBELLES and c not in aime}
    return aime, evite, budget, profil.get('quartiers', [])


def _interactions(user):
    """{lieu_id: poids} d'après le comportement réel, et l'ensemble des lieux que l'utilisateur connaît déjà."""
    from itineraries.models import Etape, ListeFavoris
    from spots.models import Lieu
    from transports.models import TrajetHistorique

    poids = {}
    trajets = TrajetHistorique.objects.filter(user=user, arrivee_lieu__isnull=False)
    for lieu_id in trajets.values_list('arrivee_lieu_id', flat=True):
        poids[lieu_id] = 0.4
    for lieu_id in Etape.objects.filter(itineraire__user=user).values_list('lieu_id', flat=True):
        poids[lieu_id] = 0.6
    favoris = set(ListeFavoris.objects.filter(user=user, lieux__isnull=False).values_list('lieux', flat=True))
    poids.update(dict.fromkeys(favoris, 1.0))
    notes = dict(user.avis.values_list('lieu_id', 'note'))
    poids.update({lieu_id: (note - 3) / 2 for lieu_id, note in notes.items()})  # 1 étoile = -1, 5 étoiles = +1
    geres = set(Lieu.objects.filter(proprietaire=user).values_list('pk', flat=True))
    for lieu_id in geres:
        poids.pop(lieu_id, None)  # gérer un lieu n'est pas une préférence de visiteur
    return {k: v for k, v in poids.items() if v}, favoris | set(notes) | geres


def recommander(user, limite=6):
    """Retourne {'personnalise': bool, 'lieux': [...], 'sources': [...]} ; chaque lieu porte .affinite et .raisons."""
    from spots.models import Lieu

    aime, evite, budget, quartiers = _gouts_declares(user)
    interactions, connus = _interactions(user)
    lieux = list(Lieu.objects.filter(statut='ACTIF').select_related('categorie', 'quartier'))
    candidats = [l for l in lieux if l.pk not in connus]
    populaires = {'personnalise': False, 'sources': [],
                  'lieux': sorted(candidats, key=lambda l: (-l.note_moyenne, -l.nombre_avis, l.pk))[:limite]}
    if not (aime or evite or budget or quartiers or interactions):
        return populaires

    attributs = {l.pk: _attributs(l) for l in lieux}
    # Un critère rare (vue mer) distingue mieux les lieux qu'un critère présent partout (Wi-Fi)
    idf = {c: 0.3 + math.log((len(lieux) + 1) / (1 + sum(c in a for a in attributs.values()))) for c in LIBELLES}
    similarites, voisins = _similarites(lieux, attributs, idf, interactions)
    categories = CATEGORIES & set(aime)
    attendu = sum(v * idf[c] for c, v in aime.items())

    for lieu in candidats:
        presents = attributs[lieu.pk]
        raisons, composantes = [], []  # composantes : (poids, valeur entre 0 et 1)
        if aime:
            trouves = sorted((c for c in aime if c in presents), key=lambda c: -idf[c] * aime[c])
            composantes.append((0.5, sum(aime[c] * idf[c] for c in trouves) / attendu))
            if trouves:
                raisons.append('Correspond à vos goûts : ' + ', '.join(LIBELLES[c] for c in trouves[:4]))
        if similarites is not None:
            composantes.append((0.35, similarites[lieu.pk]))
            if voisins.get(lieu.pk):
                raisons.append(f'Ressemble à {voisins[lieu.pk]}, que vous avez apprécié ou choisi')
            elif similarites[lieu.pk] >= 0.25:
                raisons.append('Proche du type de lieux que vous appréciez')
        if budget:
            composantes.append((0.2, 1.0 if lieu.prix_moyen <= budget else max(0.0, 2 - lieu.prix_moyen / budget)))
            if lieu.prix_moyen <= budget:
                raisons.append(f'Dans votre budget ({lieu.prix_moyen:.0f} DT en moyenne)')
        if quartiers:
            dans_quartier = bool(lieu.quartier and lieu.quartier.nom in quartiers)
            composantes.append((0.2, float(dans_quartier)))
            if dans_quartier:
                raisons.append(f'Situé à {lieu.quartier.nom}')
        composantes.append((0.1, lieu.note_moyenne / 5))
        score = sum(p * v for p, v in composantes) / sum(p for p, _ in composantes)
        score *= 0.4 ** sum(evite[c] for c in evite if c in presents)
        if categories and not categories & presents:
            score *= 0.6  # l'utilisateur a demandé un autre type de lieu
        lieu.affinite, lieu.raisons = round(100 * min(1, max(0, score))), raisons

    sources = [nom for nom, present in (
        ('vos goûts déclarés', aime or evite or budget or quartiers), ('vos favoris, avis et itinéraires', interactions),
    ) if present]
    candidats = [l for l in candidats if l.raisons and l.affinite >= AFFINITE_MINIMALE]
    if not candidats:  # rien de justifiable : ne pas prétendre personnaliser
        return populaires
    return {'personnalise': True, 'sources': sources,
            'lieux': sorted(candidats, key=lambda l: (-l.affinite, -l.note_moyenne, l.pk))[:limite]}


def recommandations_accueil(user):
    """Trois suggestions pour la page d'accueil, ou None si rien n'est personnalisable."""
    try:
        resultat = recommander(user, limite=3)
    except IAIndisponible:
        return None
    return resultat if resultat['personnalise'] and resultat['lieux'] else None


def _similarites(lieux, attributs, idf, interactions):
    """Similarité de chaque lieu avec le profil appris (Rocchio), et lieu apprécié le plus proche."""
    index = {l.pk: i for i, l in enumerate(lieux)}
    vus = [(index[pk], p) for pk, p in interactions.items() if pk in index]
    if not vus:
        return None, {}
    try:
        import numpy as np
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.preprocessing import normalize
    except ImportError as erreur:
        raise IAIndisponible from erreur

    textes = [_normaliser(f'{l.nom} {l.categorie.libelle} {l.description or ""}') for l in lieux]
    mots = TfidfVectorizer(sublinear_tf=True, token_pattern=r'\b[a-z]{4,}\b')
    try:
        contenu = mots.fit_transform(textes).toarray()
    except ValueError:  # aucun mot exploitable
        contenu = np.zeros((len(lieux), 1))
    criteres = normalize(np.array([[idf[c] if c in attributs[l.pk] else 0 for c in LIBELLES] for l in lieux]))
    matrice = normalize(np.hstack([0.8 * criteres, 0.6 * contenu]))
    profil = normalize(sum(p * matrice[i] for i, p in vus).reshape(1, -1))[0]
    similarites = np.clip(matrice @ profil, 0, 1)

    apprecies, voisins = [i for i, p in vus if p > 0], {}
    if apprecies:
        proximite = matrice @ matrice[apprecies].T
        for lieu, ligne in zip(lieux, proximite):
            meilleur = int(ligne.argmax())
            if ligne[meilleur] >= 0.5 and lieux[apprecies[meilleur]].pk != lieu.pk:
                voisins[lieu.pk] = lieux[apprecies[meilleur]].nom
    return {l.pk: float(similarites[i]) for i, l in enumerate(lieux)}, voisins
