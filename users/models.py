from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone

class Utilisateur(AbstractUser):
    ROLE_CHOICES = (
        ('VISITEUR', 'Visiteur'),
        ('PROPRIETAIRE', 'Établissement'),
        ('ADMIN', 'Administrateur'),
        ('TOURISTE', 'Visiteur (Touriste)'),
        ('RESIDENT', 'Visiteur (Résident)'),
        ('MODERATEUR', 'Modérateur'),
    )
    LANGUE_CHOICES = (
        ('FR', 'Français'),
        ('EN', 'English'),
        ('AR', 'العربية'),
    )
    STATUT_COMPTE_CHOICES = (
        ('ACTIF', 'Actif'),
        ('SUSPENDU', 'Suspendu'),
        ('ARCHIVE', 'Archivé'),
    )

    nom = models.CharField(max_length=150, blank=True, null=True, verbose_name="Nom complet")
    telephone = models.CharField(max_length=30, blank=True, null=True, verbose_name="Numéro de téléphone")
    langue = models.CharField(max_length=5, choices=LANGUE_CHOICES, default='FR', verbose_name="Langue préférée")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='VISITEUR', verbose_name="Rôle utilisateur")
    avatar_url = models.CharField(max_length=500, blank=True, null=True, default='')
    photo_profil = models.ImageField(upload_to='avatars/', null=True, blank=True, verbose_name="Photo de profil")
    points = models.IntegerField(default=50, verbose_name="Points de découverte")
    niveau_confiance = models.FloatField(default=1.0, verbose_name="Score de confiance utilisateur")
    est_guide_local = models.BooleanField(default=False, verbose_name="Badge Guide Local Certifié")
    date_inscription = models.DateTimeField(default=timezone.now, verbose_name="Date d'inscription")

    # Cycle de vie du compte (modifié uniquement via users.cycle_vie, qui synchronise is_active)
    statut_compte = models.CharField(max_length=10, choices=STATUT_COMPTE_CHOICES, default='ACTIF', db_index=True, verbose_name="Statut du compte")
    suspension_motif = models.CharField(max_length=300, blank=True, default='', verbose_name="Motif de suspension")
    suspension_fin = models.DateTimeField(null=True, blank=True, verbose_name="Fin de suspension")

    # Vérification de l'email. Le défaut « vérifié » ne concerne que les comptes existants ou créés par l'administration :
    # l'inscription publique (InscriptionForm) et le changement d'adresse (ProfilUpdateForm) le remettent à faux.
    email_verifie = models.BooleanField(default=True, verbose_name="Email vérifié")
    email_verifie_le = models.DateTimeField(null=True, blank=True, verbose_name="Date de vérification de l'email")

    class Meta(AbstractUser.Meta):
        # Permissions que l'administrateur peut déléguer individuellement à un modérateur
        permissions = [
            ('suspendre_utilisateur', 'Suspendre et réactiver des comptes'),
            ('exporter_utilisateurs', 'Exporter les utilisateurs en PDF'),
            ('voir_score_risque', 'Consulter et calculer les scores de risque IA'),
            ('voir_journal', "Consulter le journal d'activité"),
        ]

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"

    @property
    def suspension_expiree(self):
        return bool(
            self.statut_compte == 'SUSPENDU' and self.suspension_fin and self.suspension_fin <= timezone.now()
        )

    def signaler_avis(self, avis, motif, description=""):
        """Méthode signalerAvis() définie dans le diagramme de classes UML."""
        from spots.models import Signalement
        return Signalement.objects.create(user=self, avis=avis, lieu=avis.lieu, motif=motif, description=description)

    @property
    def has_custom_avatar(self):
        return bool(self.photo_profil or (self.avatar_url and self.avatar_url.strip()))

    @property
    def avatar_display(self):
        if self.photo_profil:
            return self.photo_profil.url
        if self.avatar_url and self.avatar_url.strip():
            return self.avatar_url
        return None

    def save(self, *args, **kwargs):
        if not self.nom and (self.first_name or self.last_name):
            self.nom = f"{self.first_name} {self.last_name}".strip()
        super().save(*args, **kwargs)

    @property
    def titre_explorateur(self):
        if self.points >= 500:
            return "Ambassadeur de Tunis"
        elif self.points >= 250:
            return "Guide Local d'Élite"
        elif self.points >= 100:
            return "Explorateur Avancé"
        return "Nouveau Curieux"

class Preference(models.Model):
    user = models.OneToOneField(Utilisateur, on_delete=models.CASCADE, related_name='preference')
    budget_max = models.FloatField(default=100.0, verbose_name="Budget max habituel (DT)")
    ambiances = models.CharField(max_length=255, default='romantique,terrasse,calme', help_text="Comma-separated: romantique,terrasse,famille,amis,etudiant,vue_mer")
    regimes = models.CharField(max_length=255, default='halal', help_text="Comma-separated: halal,vegetarien,sans_gluten")

    # Profil de goûts IA (A2)
    description_libre = models.TextField(blank=True, default='', max_length=1000, verbose_name="Mes goûts en langage naturel")
    profil_ia = models.JSONField(default=dict, blank=True, verbose_name="Préférences structurées par l'IA")
    date_analyse = models.DateTimeField(null=True, blank=True)

    def enregistrer(self):
        """Méthode métier enregistrer() définie dans le diagramme de classes."""
        self.save()

    def __str__(self):
        return f"Préférences de {self.user.username}"

class Badge(models.Model):
    nom = models.CharField(max_length=100)
    description = models.TextField()
    icone = models.CharField(max_length=50, default='award') # FontAwesome
    points_requis = models.IntegerField(default=100)

    def __str__(self):
        return self.nom

class UserBadge(models.Model):
    user = models.ForeignKey(Utilisateur, on_delete=models.CASCADE, related_name='badges')
    badge = models.ForeignKey(Badge, on_delete=models.CASCADE)
    date_obtention = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('user', 'badge')

    def __str__(self):
        return f"{self.user.username} - {self.badge.nom}"

class Notification(models.Model):
    user = models.ForeignKey(Utilisateur, on_delete=models.CASCADE, related_name='notifications')
    titre = models.CharField(max_length=200)
    message = models.TextField()
    lien = models.CharField(max_length=255, blank=True, null=True)
    date_envoi = models.DateTimeField(default=timezone.now)
    est_lue = models.BooleanField(default=False)

    class Meta:
        ordering = ['-date_envoi']

    def __str__(self):
        return f"{self.titre} pour {self.user.username}"

    def marquer_comme_lue(self):
        """Méthode marquerCommeLue() définie dans le diagramme UML."""
        self.est_lue = True
        self.save(update_fields=['est_lue'])

    @classmethod
    def envoyer(cls, user, titre, message, lien=""):
        """Méthode envoyer() définie dans le diagramme UML."""
        return cls.objects.create(user=user, titre=titre, message=message, lien=lien)


class JournalActivite(models.Model):
    """Journal d'audit : connexions, actions des utilisateurs et des administrateurs (N1)."""
    ACTION_CHOICES = (
        ('CONNEXION', 'Connexion réussie'),
        ('ECHEC_CONNEXION', 'Échec de connexion'),
        ('DECONNEXION', 'Déconnexion'),
        ('INSCRIPTION', 'Inscription'),
        ('VERIF_ENVOI', 'Email de vérification envoyé'),
        ('EMAIL_VERIFIE', 'Adresse email vérifiée'),
        ('MDP_DEMANDE', 'Formulaire mot de passe oublié'),
        ('MDP_LIEN', 'Lien de réinitialisation demandé'),
        ('MDP_CHANGE', 'Mot de passe réinitialisé'),
        ('PROFIL', 'Profil modifié'),
        ('PREFERENCES', 'Préférences modifiées'),
        ('SESSIONS', 'Sessions fermées à distance'),
        ('CREATION', 'Contenu publié'),
        ('SUPPRESSION', 'Contenu supprimé'),
        ('MODERATION', 'Décision de modération'),
        ('SUSPENSION', 'Compte suspendu'),
        ('REACTIVATION', 'Compte réactivé'),
        ('ARCHIVAGE', 'Compte archivé'),
        ('ROLE', 'Rôle modifié'),
        ('PERMISSIONS', 'Permissions modifiées'),
        ('COMPTE_SUPPRIME', 'Compte supprimé définitivement'),
        ('EXPORT_PDF', 'Export PDF'),
        ('ANALYSE_RISQUE', 'Analyse de risque IA'),
    )
    # Actions internes à l'administration, jamais montrées à l'utilisateur concerné
    ACTIONS_INTERNES = ('EXPORT_PDF', 'ANALYSE_RISQUE')

    user = models.ForeignKey(
        Utilisateur, on_delete=models.SET_NULL, null=True, blank=True, related_name='journal',
        verbose_name="Compte concerné"
    )
    acteur = models.ForeignKey(
        Utilisateur, on_delete=models.SET_NULL, null=True, blank=True, related_name='actions_effectuees',
        verbose_name="Auteur de l'action"
    )
    # Copie du nom : l'historique reste lisible même après suppression du compte
    identifiant = models.CharField(max_length=150, blank=True, default='')
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    description = models.CharField(max_length=400, blank=True, default='')
    adresse_ip = models.GenericIPAddressField(null=True, blank=True)
    agent = models.CharField(max_length=300, blank=True, default='')
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['user', '-date'], name='journal_user_date'),
            models.Index(fields=['action', '-date'], name='journal_action_date'),
        ]

    def __str__(self):
        return f"{self.get_action_display()} - {self.identifiant}"

    @property
    def appareil(self):
        from .journal import decrire_appareil
        return decrire_appareil(self.agent)


class SessionUtilisateur(models.Model):
    """Métadonnées des sessions Django ouvertes, pour la gestion des appareils connectés (N1)."""
    user = models.ForeignKey(Utilisateur, on_delete=models.CASCADE, related_name='sessions_ouvertes')
    session_key = models.CharField(max_length=40, unique=True)
    adresse_ip = models.GenericIPAddressField(null=True, blank=True)
    agent = models.CharField(max_length=300, blank=True, default='')
    date_creation = models.DateTimeField(default=timezone.now)
    derniere_activite = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-derniere_activite']

    def __str__(self):
        return f"Session de {self.user.username} ({self.appareil})"

    @property
    def appareil(self):
        from .journal import decrire_appareil
        return decrire_appareil(self.agent)


class EvaluationRisque(models.Model):
    """Dernier résultat du détecteur de comptes suspects (A1)."""
    user = models.OneToOneField(Utilisateur, on_delete=models.CASCADE, related_name='evaluation_risque')
    score = models.PositiveSmallIntegerField(default=0, db_index=True)
    facteurs = models.JSONField(default=list, blank=True)
    recommandations = models.JSONField(default=list, blank=True)
    taille_population = models.PositiveIntegerField(default=0)
    date_calcul = models.DateTimeField(default=timezone.now)

    SEUIL_MOYEN = 35
    SEUIL_ELEVE = 65

    def __str__(self):
        return f"Risque {self.score}/100 - {self.user.username}"

    @property
    def niveau(self):
        if self.score >= self.SEUIL_ELEVE:
            return 'ELEVE'
        return 'MOYEN' if self.score >= self.SEUIL_MOYEN else 'FAIBLE'

    @property
    def niveau_libelle(self):
        return {'ELEVE': 'Élevé', 'MOYEN': 'Moyen', 'FAIBLE': 'Faible'}[self.niveau]
