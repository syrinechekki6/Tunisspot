"""Détecteur de comptes suspects (A1).

Apprentissage non supervisé : un Isolation Forest (scikit-learn) est entraîné sur le comportement réel de
tous les comptes et mesure à quel point chacun s'en écarte. Le score final combine :
  - l'anomalie : score de la forêt, situé entre un comportement normal (0) et un comportement extrême (1) ;
  - la gravité : intensité des signaux observés, pour qu'un compte simplement inhabituel ne soit pas accusé.
Les seuils et les poids ci-dessous sont des choix d'expert, ils ne sont pas appris.
Le résultat aide l'administrateur à enquêter ; il ne déclenche jamais de sanction.
"""
import ipaddress
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import EvaluationRisque, JournalActivite, Utilisateur

POPULATION_MINIMALE = 10
POPULATION_FIABLE = 200
MAX_COMMENTAIRES = 5000
SEUIL_SIMILARITE = 0.85
LONGUEUR_MIN_COMMENTAIRE = 20


class AnalyseImpossible(Exception):
    pass


@dataclass(frozen=True)
class Signal:
    code: str
    libelle: str
    tolerance: float  # jusqu'à cette valeur, le comportement est considéré comme normal
    extreme: float    # à partir de cette valeur, le signal est à son maximum
    poids: float      # gravité maximale de ce signal pris isolément
    conseil: str


SIGNAUX = (
    Signal('echecs', 'Échecs de connexion sur 30 jours', 4, 25, 0.45,
           "Comparer les adresses IP des échecs et des connexions réussies : le compte est peut-être la cible d'une "
           "attaque plutôt que son auteur."),
    Signal('ips', 'Adresses IP différentes sur 7 jours', 4, 15, 0.45,
           "Vérifier si les connexions viennent d'appareils cohérents ; un partage ou un vol de compte est possible."),
    Signal('ip_partagee', 'Autres comptes utilisant la même adresse IP', 3, 10, 0.55,
           "Examiner les comptes qui partagent cette adresse IP (faux comptes, ou simplement famille ou établissement)."),
    Signal('rafale_avis', 'Avis publiés en 24 heures (maximum)', 4, 14, 0.65,
           "Relire les avis publiés pendant la rafale et vérifier que les visites sont plausibles."),
    Signal('copies', "Avis quasi identiques à d'autres avis", 1, 6, 0.75,
           "Comparer les avis au texte presque identique : ils peuvent avoir été copiés ou générés en série."),
    Signal('ecart_notes', 'Écart moyen avec la note des autres visiteurs', 1.8, 3.6, 0.5,
           "Vérifier si les notes visent à avantager ou à pénaliser certains établissements."),
    Signal('signalements_recus', 'Signalements reçus sur ses avis', 1, 7, 0.65,
           "Traiter les signalements reçus avant toute décision."),
    Signal('rejets', 'Contenus rejetés par la modération', 1, 7, 0.65,
           "Consulter les motifs des rejets précédents et envisager un avertissement."),
    Signal('rafale_lieux', 'Lieux proposés en 24 heures (maximum)', 4, 12, 0.55,
           "Vérifier l'existence réelle des lieux proposés."),
    Signal('rafale_signalements', 'Signalements émis en 24 heures (maximum)', 4, 14, 0.55,
           "Vérifier si les signalements émis sont fondés ou servent à nuire à un établissement."),
    Signal('reservations', 'Réservations jamais confirmées', 3, 10, 0.45,
           "Contrôler si des places ont été bloquées sans intention de participer."),
)


def _max_en_24h(dates):
    dates, debut, maximum = sorted(dates), 0, 0
    for fin, date in enumerate(dates):
        while date - dates[debut] > timedelta(hours=24):
            debut += 1
        maximum = max(maximum, fin - debut + 1)
    return maximum


def _ip_exploitable(ip):
    """Une IP locale (localhost, réseau privé) est commune à tout le monde et n'indique rien."""
    adresse = ipaddress.ip_address(ip)
    if adresse.is_loopback or adresse.is_link_local:
        return False
    if adresse.version == 6:
        return adresse not in ipaddress.ip_network('fc00::/7')
    return not any(adresse in ipaddress.ip_network(r) for r in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def _compter_copies(avis):
    """Nombre d'avis par utilisateur dont le texte est quasi identique à un autre (TF-IDF + similarité cosinus)."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.neighbors import NearestNeighbors

    textes = [(a['user_id'], a['commentaire'].strip()) for a in avis
              if len((a['commentaire'] or '').strip()) >= LONGUEUR_MIN_COMMENTAIRE][:MAX_COMMENTAIRES]
    copies = defaultdict(int)
    if len(textes) < 2:
        return copies
    matrice = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 4), strip_accents='unicode').fit_transform(t for _, t in textes)
    distances, _ = NearestNeighbors(n_neighbors=2, metric='cosine').fit(matrice).kneighbors(matrice)
    for (user_id, _), distance in zip(textes, distances[:, 1]):
        if 1 - distance >= SEUIL_SIMILARITE:
            copies[user_id] += 1
    return copies


def extraire_comportements():
    """Retourne {user_id: {code du signal: valeur}} à partir des données réelles de la base."""
    from events.models import ReservationBillet
    from spots.models import Avis, Lieu, Photo, Signalement

    maintenant = timezone.now()
    valeurs = {pk: {s.code: 0 for s in SIGNAUX}
               for pk in Utilisateur.objects.exclude(statut_compte='ARCHIVE').values_list('pk', flat=True)}

    def definir(code, donnees):
        for user_id, valeur in donnees.items():
            if user_id in valeurs:
                valeurs[user_id][code] = valeur

    def compter(code, ids):
        for user_id in ids:
            if user_id in valeurs:
                valeurs[user_id][code] += 1

    def rafales(code, lignes):
        dates = defaultdict(list)
        for user_id, date in lignes:
            dates[user_id].append(date)
        definir(code, {u: _max_en_24h(d) for u, d in dates.items()})

    journal = JournalActivite.objects.filter(user__isnull=False, date__gte=maintenant - timedelta(days=30)).order_by()
    compter('echecs', journal.filter(action='ECHEC_CONNEXION').values_list('user_id', flat=True))
    ips_recentes, comptes_par_ip = defaultdict(set), defaultdict(set)
    connexions = journal.filter(action__in=('CONNEXION', 'INSCRIPTION'), adresse_ip__isnull=False)
    for user_id, ip, date in connexions.values_list('user_id', 'adresse_ip', 'date'):
        if _ip_exploitable(ip):
            comptes_par_ip[ip].add(user_id)
            if date >= maintenant - timedelta(days=7):
                ips_recentes[user_id].add(ip)
    definir('ips', {u: len(ips) for u, ips in ips_recentes.items()})
    partages = defaultdict(int)
    for comptes in comptes_par_ip.values():
        for user_id in comptes:
            partages[user_id] = max(partages[user_id], len(comptes) - 1)
    definir('ip_partagee', partages)

    avis = list(Avis.objects.order_by('-date_publication').values(
        'user_id', 'lieu_id', 'note', 'commentaire', 'date_publication', 'nombre_signalements', 'statut_moderation'))
    rafales('rafale_avis', ((a['user_id'], a['date_publication']) for a in avis))
    definir('copies', _compter_copies(avis))
    compter('rejets', (a['user_id'] for a in avis if a['statut_moderation'] == 'REJETE'))
    notes_lieu, ecarts, recus = defaultdict(list), defaultdict(list), defaultdict(int)
    for a in avis:
        notes_lieu[a['lieu_id']].append((a['user_id'], a['note']))
        recus[a['user_id']] += a['nombre_signalements']
    for a in avis:
        autres = [note for user_id, note in notes_lieu[a['lieu_id']] if user_id != a['user_id']]
        if len(autres) >= 2:
            ecarts[a['user_id']].append(abs(a['note'] - sum(autres) / len(autres)))
    definir('signalements_recus', recus)
    definir('ecart_notes', {u: round(sum(e) / len(e), 2) for u, e in ecarts.items() if len(e) >= 3})

    compter('rejets', Photo.objects.filter(statut_moderation='REJETE').values_list('user_id', flat=True))
    rafales('rafale_lieux', Lieu.objects.filter(proprietaire__isnull=False).values_list('proprietaire_id', 'date_creation'))
    rafales('rafale_signalements', Signalement.objects.filter(user__isnull=False).values_list('user_id', 'date_signalement'))
    non_confirmees = ReservationBillet.objects.filter(
        utilisateur__isnull=False, statut__in=('EN_ATTENTE_VERIF', 'EXPIREE'), otp_expire_at__lt=maintenant)
    compter('reservations', non_confirmees.values_list('utilisateur_id', flat=True))
    return valeurs


class DetecteurAnomalies:
    """Isolation Forest entraîné sur une matrice (comptes x signaux) normalisée entre 0 et 1."""

    def __init__(self, matrice):
        import numpy as np
        from sklearn.ensemble import IsolationForest

        self.np = np
        self.poids = np.array([s.poids for s in SIGNAUX])
        self.foret = IsolationForest(n_estimators=200, random_state=42).fit(matrice)
        normal, extreme = -self.foret.score_samples(np.vstack([np.zeros(len(SIGNAUX)), np.ones(len(SIGNAUX))]))
        self.normal, self.etendue = normal, extreme - normal

    def scores(self, matrice):
        if self.etendue < 1e-9:  # tous les comptes ont le même comportement : aucune anomalie
            return self.np.zeros(len(matrice))
        anomalie = self.np.clip((-self.foret.score_samples(matrice) - self.normal) / self.etendue, 0, 1)
        gravite = 1 - self.np.prod(1 - self.poids * matrice, axis=1)
        # Moyenne géométrique : il faut à la fois s'écarter des autres et présenter des signaux sérieux
        return 100 * self.np.sqrt(anomalie * gravite)

    def contributions(self, ligne):
        """Baisse du score lorsque chaque signal est ramené à la normale, les autres étant inchangés."""
        actifs = self.np.flatnonzero(ligne)
        if not len(actifs):
            return []
        variantes = self.np.repeat(ligne[None, :], len(actifs) + 1, axis=0)
        for i, colonne in enumerate(actifs, 1):
            variantes[i, colonne] = 0
        scores = self.scores(variantes)
        baisses = self.np.clip(scores[0] - scores[1:], 0, None)
        total = baisses.sum()
        if total <= 0:
            return []
        return sorted(((int(c), float(b / total)) for c, b in zip(actifs, baisses) if b > 0), key=lambda x: -x[1])


def normaliser(valeurs):
    import numpy as np
    brut = np.array([[v[s.code] for s in SIGNAUX] for v in valeurs], dtype=float)
    bas, haut = np.array([s.tolerance for s in SIGNAUX]), np.array([s.extreme for s in SIGNAUX])
    return np.clip((brut - bas) / (haut - bas), 0, 1)


def calculer():
    """Calcule les évaluations (non enregistrées) de toute la population."""
    comportements = extraire_comportements()
    if len(comportements) < POPULATION_MINIMALE:
        raise AnalyseImpossible(
            f"il faut au moins {POPULATION_MINIMALE} comptes pour comparer les comportements ({len(comportements)} actuellement).")
    try:
        matrice = normaliser(comportements.values())
        detecteur = DetecteurAnomalies(matrice)
    except ImportError as erreur:
        raise AnalyseImpossible("la bibliothèque scikit-learn n'est pas installée.") from erreur

    evaluations = []
    for (user_id, valeurs), ligne, score in zip(comportements.items(), matrice, detecteur.scores(matrice)):
        facteurs, conseils = [], []
        for colonne, part in detecteur.contributions(ligne)[:4]:
            signal = SIGNAUX[colonne]
            facteurs.append({'libelle': signal.libelle, 'valeur': valeurs[signal.code],
                             'habituel': signal.tolerance, 'part': round(100 * part)})
            conseils.append(signal.conseil)
        score = round(float(score))
        if score >= EvaluationRisque.SEUIL_ELEVE:
            conseils.append("Si les vérifications confirment un abus, envisager une suspension temporaire motivée.")
        elif not conseils:
            conseils.append("Aucune vérification particulière.")
        evaluations.append(EvaluationRisque(
            user_id=user_id, score=score, facteurs=facteurs, recommandations=conseils, taille_population=len(comportements)))
    return evaluations


def evaluer_population():
    evaluations = calculer()
    with transaction.atomic():
        EvaluationRisque.objects.all().delete()
        EvaluationRisque.objects.bulk_create(evaluations)
    return {
        'total': len(evaluations),
        'eleves': sum(e.score >= EvaluationRisque.SEUIL_ELEVE for e in evaluations),
        'indicatif': len(evaluations) < POPULATION_FIABLE,
    }
