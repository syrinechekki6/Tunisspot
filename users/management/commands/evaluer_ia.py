"""Mesure les deux modules IA. Les anomalies ne sont évaluables que dans la base de démonstration (TUNISSPOT_DEMO=1)."""
from django.conf import settings
from django.core.management.base import BaseCommand

from users import ia_corpus, ia_gouts, ia_risque
from users.management.commands.creer_demo import PREFIXE_SUSPECT
from users.models import EvaluationRisque, Utilisateur


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options):
        self.gouts()
        if settings.MODE_DEMO:
            self.risque()
        else:
            self.stdout.write("\nDétecteur de risque : aucune vérité terrain dans la base réelle, mesure impossible.")

    def gouts(self):
        phrases, attendus = ia_corpus.charger(ia_corpus.EVALUATION)
        predits = [set(p) for p in ia_gouts.classer(phrases)]
        justes = sum(len(p & a) for p, a in zip(predits, attendus))
        precision = justes / max(1, sum(map(len, predits)))
        rappel = justes / max(1, sum(map(len, attendus)))
        self.stdout.write(
            f"Profil de goûts, {len(phrases)} phrases jamais vues à l'entraînement : précision {precision:.0%}, rappel {rappel:.0%}, "
            f"phrases entièrement correctes {sum(p == a for p, a in zip(predits, attendus))}/{len(phrases)}")

    def risque(self):
        from sklearn.metrics import roc_auc_score

        noms = dict(Utilisateur.objects.values_list('pk', 'username'))
        resultats = [(noms[e.user_id], e.score) for e in ia_risque.calculer()]
        verite = [nom.startswith(PREFIXE_SUSPECT) for nom, _ in resultats]
        scores = [score for _, score in resultats]
        k = sum(verite)
        meilleurs = sorted(zip(scores, verite), key=lambda x: -x[0])[:k]
        self.stdout.write(f"\nDétecteur de risque, données SIMULÉES ({len(scores)} comptes dont {k} anomalies injectées) :")
        self.stdout.write(f"  AUC {roc_auc_score(verite, scores):.3f}, précision parmi les {k} premiers {sum(v for _, v in meilleurs) / k:.0%}")
        for libelle, seuil in (('moyen ou élevé', EvaluationRisque.SEUIL_MOYEN), ('élevé', EvaluationRisque.SEUIL_ELEVE)):
            trouves = sum(s >= seuil and v for s, v in zip(scores, verite))
            faux = sum(s >= seuil and not v for s, v in zip(scores, verite))
            self.stdout.write(f"  Risque {libelle} (score >= {seuil}) : {trouves}/{k} anomalies trouvées, {faux} fausse(s) alerte(s)")
        self.stdout.write(
            "  Les scénarios simulés ont été conçus avec les mêmes signaux que le détecteur : ces chiffres valident "
            "le mécanisme, pas la fiabilité sur de vraies fraudes.")
