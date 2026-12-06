"""Crée la base de démonstration : catalogue du projet + activité SIMULÉE de comptes fictifs.
Uniquement avec TUNISSPOT_DEMO=1, dans db_demo.sqlite3 : la base réelle n'est jamais modifiée."""
import random
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

PREFIXE_SUSPECT = 'demo_suspect_'

DEBUTS = ("Nous avons passé un moment", "Visite", "Après-midi", "Soirée", "Première fois ici, expérience", "Déjeuner", "Retour", "Halte")
QUALITES = {1: ("décevante", "très mauvaise"), 2: ("moyenne", "plutôt décevante"), 3: ("correcte", "sans plus"),
            4: ("agréable", "très sympathique"), 5: ("formidable", "mémorable")}
DETAILS = ("le personnel était attentif", "l'attente a duré {n} minutes", "le thé aux pignons coûte {n} dinars", "la vue vaut le détour",
           "les enfants se sont amusés", "il y avait {n} personnes devant nous", "la musique était un peu forte", "les toilettes étaient propres",
           "le parking était complet", "on nous a offert des pâtisseries", "la décoration rappelle les maisons de la médina",
           "le quartier est facile d'accès en TGM", "la carte mériterait plus de choix", "nous étions {n} à table", "le coucher de soleil était superbe")
FINS = ("Nous reviendrons en {m}.", "À éviter en {m}.", "Conseillé par un ami de {v}.", "Parfait pour des visiteurs de {v}.", "Réservez en {m}.")
MOIS = ("janvier", "mars", "avril", "mai", "juin", "juillet", "septembre", "octobre", "décembre")
VILLES = ("Sousse", "Bizerte", "Sfax", "Nabeul", "Paris", "Lyon", "Alger", "Rome", "Kairouan", "Djerba")


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument('--comptes', type=int, default=300)
        parser.add_argument('--graine', type=int, default=1)

    def handle(self, *args, **options):
        if not settings.MODE_DEMO:
            raise CommandError("Commande réservée à l'environnement de démonstration : définissez TUNISSPOT_DEMO=1.")
        call_command('migrate', verbosity=0)
        call_command('flush', interactive=False, verbosity=0)
        from seed_tunisspot import seed
        seed()
        self.simuler(options['comptes'], random.Random(options['graine']))
        self.stdout.write(self.style.SUCCESS("Base de démonstration prête (données simulées). Lancez l'analyse depuis le Back-Office."))

    def simuler(self, nombre, alea):
        from events.models import Evenement, ReservationBillet
        from spots.models import Avis, Lieu, Signalement
        from users.models import JournalActivite, Utilisateur

        maintenant = timezone.now()
        lieux = list(Lieu.objects.filter(statut='ACTIF'))
        qualite = {l.pk: alea.choice((3.5, 4, 4.5)) for l in lieux}
        evenement = Evenement.objects.first()
        avis, journal, signalements = [], [], []

        def creer(prefixe, n):
            debut = Utilisateur.objects.count()
            comptes = [Utilisateur(
                username=f'{prefixe}{debut + i}', nom=f'Compte simulé {debut + i}', email=f'{prefixe}{debut + i}@example.com',
                role=alea.choice(('VISITEUR', 'RESIDENT', 'TOURISTE')), points=alea.randint(0, 400), password='!',
                date_inscription=maintenant - timedelta(days=alea.randint(5, 400)),
            ) for i in range(n)]
            Utilisateur.objects.bulk_create(comptes)
            return list(Utilisateur.objects.filter(username__in=[c.username for c in comptes]))

        def ip():
            return f'{alea.choice((41, 102, 197, 196))}.{alea.randint(1, 254)}.{alea.randint(1, 254)}.{alea.randint(1, 254)}'

        def connecter(u, n, adresses, jours=30, action='CONNEXION'):
            for _ in range(n):
                date = maintenant - timedelta(minutes=alea.randint(1, jours * 1440))
                journal.append(JournalActivite(
                    user=u, acteur=u if action == 'CONNEXION' else None, identifiant=u.username, action=action,
                    description='Simulation', adresse_ip=alea.choice(adresses), date=date))
                if action == 'CONNEXION' and (u.last_login is None or date > u.last_login):
                    u.last_login = date

        def commentaire(note):
            details = alea.sample(DETAILS, alea.randint(1, 3))
            texte = f"{alea.choice(DEBUTS)} {alea.choice(QUALITES[note])} : {', '.join(details)}. {alea.choice(FINS)}"
            return texte.replace('{n}', str(alea.randint(2, 40))).replace('{m}', alea.choice(MOIS)).replace('{v}', alea.choice(VILLES))

        def noter(u, lieu, date, note=None, texte=None, **champs):
            note = note or min(5, max(1, round(alea.gauss(qualite[lieu.pk], 0.8))))
            avis.append(Avis(user=u, lieu=lieu, note=note, commentaire=texte or commentaire(note), date_publication=date, **champs))

        # --- Comptes ordinaires, avec des cas limites légitimes
        ordinaires = creer('demo_', nombre)
        wifi_cafe = ip()
        for i, u in enumerate(ordinaires):
            maison = [ip() for _ in range(alea.choice((1, 1, 2, 3)))]
            if i < 5:
                maison.append(wifi_cafe)  # clients d'un même café
            connecter(u, alea.randint(1, 12), maison)
            connecter(u, alea.choice((0, 0, 0, 1, 2, 5)), maison, action='ECHEC_CONNEXION')
            for lieu in alea.sample(lieux, min(len(lieux), alea.choice((0, 0, 1, 1, 2, 3, 5)))):
                noter(u, lieu, maintenant - timedelta(hours=alea.randint(1, 4000)), nombre_signalements=int(alea.random() < 0.04))
        for u in ordinaires[5:15]:  # visiteurs enthousiastes : plusieurs avis sincères le même jour
            jour = maintenant - timedelta(days=alea.randint(2, 60))
            for lieu in alea.sample(lieux, min(len(lieux), alea.randint(4, 6))):
                noter(u, lieu, jour + timedelta(minutes=alea.randint(0, 600)))

        # --- Anomalies injectées
        n = max(3, nombre // 60)
        for u in creer(PREFIXE_SUSPECT + 'avis_', n):  # faux avis en série
            connecter(u, 3, [ip()])
            jour, texte = maintenant - timedelta(days=alea.randint(1, 20)), commentaire(1)
            for _ in range(alea.randint(5, 14)):
                noter(u, alea.choice(lieux), jour + timedelta(minutes=alea.randint(0, 300)), note=1, texte=texte)
        adresse, texte = ip(), commentaire(5)
        for u in creer(PREFIXE_SUSPECT + 'ferme_', n + 3):  # faux comptes pilotés depuis la même adresse
            connecter(u, 2, [adresse])
            for _ in range(alea.randint(2, 4)):
                noter(u, lieux[0], maintenant - timedelta(days=3, minutes=alea.randint(0, 600)), note=5, texte=texte)
        for u in creer(PREFIXE_SUSPECT + 'vole_', n):  # compte attaqué ou volé
            connecter(u, 14, [ip() for _ in range(alea.randint(7, 14))], jours=6)
            connecter(u, alea.randint(12, 40), [ip() for _ in range(8)], action='ECHEC_CONNEXION')
        for u in creer(PREFIXE_SUSPECT + 'toxique_', n):  # contenus signalés et rejetés
            connecter(u, 4, [ip()])
            for _ in range(alea.randint(3, 7)):
                noter(u, alea.choice(lieux), maintenant - timedelta(days=alea.randint(1, 90)), note=1,
                      statut_moderation=alea.choice(('REJETE', 'REJETE', 'APPROUVE')), nombre_signalements=alea.randint(0, 3))
        for u in creer(PREFIXE_SUSPECT + 'abus_', n):  # signalements abusifs et places bloquées
            connecter(u, 3, [ip()])
            signalements += [Signalement(
                user=u, lieu=alea.choice(lieux), motif='FERME', description='Simulation',
                date_signalement=maintenant - timedelta(days=2, minutes=alea.randint(0, 400))) for _ in range(alea.randint(6, 15))]
            for _ in range(alea.randint(3, 9) if evenement else 0):
                ReservationBillet.objects.create(
                    evenement=evenement, utilisateur=u, nom_complet=u.nom, email=u.email, telephone='00000000',
                    otp_email_code='000000', otp_expire_at=maintenant - timedelta(days=1))

        Avis.objects.bulk_create(avis)
        JournalActivite.objects.bulk_create(journal)
        Signalement.objects.bulk_create(signalements)
        connectes = {j.user_id: j.user for j in journal}
        Utilisateur.objects.bulk_update(connectes.values(), ['last_login'])
        for lieu in lieux:
            lieu.calculer_note_moyenne()
        self.stdout.write(f"{Utilisateur.objects.count()} comptes, {len(avis)} avis et {len(journal)} connexions simulés.")
