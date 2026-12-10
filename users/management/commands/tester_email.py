"""Vérifie la configuration Gmail SMTP sans jamais afficher le mot de passe d'application."""
from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument('--envoyer', action='store_true', help="Envoie aussi un vrai email de test")
        parser.add_argument('--a', help="Destinataire du test (par défaut : l'adresse Gmail configurée)")

    def handle(self, *args, **options):
        self.stdout.write(f"Backend : {settings.EMAIL_BACKEND}")
        if not settings.EMAIL_IS_REAL_SMTP:
            raise CommandError(
                "Gmail n'est pas actif : renseignez EMAIL_HOST_USER et EMAIL_HOST_PASSWORD dans .env, "
                "et vérifiez que EMAIL_MODE ne vaut pas « console ».")
        self.stdout.write(f"Serveur : {settings.EMAIL_HOST}:{settings.EMAIL_PORT} (TLS : {settings.EMAIL_USE_TLS})")
        self.stdout.write(f"Compte : {settings.EMAIL_HOST_USER} - mot de passe d'application : "
                          f"{len(settings.EMAIL_HOST_PASSWORD)} caractères (16 attendus)")
        connexion = get_connection()
        try:
            connexion.open()
            self.stdout.write(self.style.SUCCESS("Connexion et authentification Gmail réussies."))
            if options['envoyer']:
                destinataire = options['a'] or settings.EMAIL_HOST_USER
                EmailMessage('TunisSpot - Test Gmail SMTP', "Cet email confirme que l'envoi Gmail fonctionne.",
                             to=[destinataire], connection=connexion).send()
                self.stdout.write(self.style.SUCCESS(f"Email accepté par Gmail pour {destinataire}. Vérifiez la réception (et les spams)."))
        except Exception as erreur:
            code = getattr(erreur, 'smtp_code', '')
            conseil = ("identifiants refusés : utilisez un mot de passe d'application Google, pas votre mot de passe Gmail"
                       if code == 535 else "vérifiez la connexion Internet et l'accès au port 587")
            raise CommandError(f"Échec {type(erreur).__name__} {code} : {conseil}.") from None
        finally:
            connexion.close()
