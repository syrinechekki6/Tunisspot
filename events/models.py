import hashlib
import hmac
import uuid
from django.conf import settings
from django.db import models
from django.utils import timezone
from spots.models import Lieu
from users.models import Utilisateur


class Evenement(models.Model):
    CATEGORIE_CHOICES = (
        ('Concert & Musique', 'Concert & Musique'),
        ('Art & Exposition', 'Art & Exposition'),
        ('Gastronomie & Brunch', 'Gastronomie & Brunch'),
        ('Festival & Fête', 'Festival & Fête'),
        ('Sortie Plein Air', 'Sortie Plein Air'),
    )

    THEME_BILLET_CHOICES = (
        ('ROYAL_GOLD', 'Royal Medina Gold (Noir & Or Impérial)'),
        ('CARTHAGE_NIGHT', 'Nuit Étoilée Carthage (Bleu Nuit & Turquoise)'),
        ('MEDINA_TERRACOTTA', 'Médina Heritage (Bordeaux & Terracotta)'),
        ('SUNSET_FESTIVAL', 'Sunset Rooftop (Violet & Corail)'),
    )

    lieu = models.ForeignKey(Lieu, on_delete=models.CASCADE, related_name='evenements')
    titre = models.CharField(max_length=200)
    description = models.TextField()
    programme_details = models.TextField(
        blank=True,
        null=True,
        verbose_name="Programme & Conditions d'accès",
        help_text="Horaires des passages, dress code, accès VIP, consignes..."
    )
    date_debut = models.DateTimeField()
    date_fin = models.DateTimeField()
    image = models.CharField(
        max_length=500,
        default='https://images.unsplash.com/photo-1514525253161-7a46d19cd819?auto=format&fit=crop&w=800&q=80'
    )
    prix = models.FloatField(default=0.0, help_text="0 si gratuit, sinon tarif en DT")
    capacite_max = models.PositiveIntegerField(default=100, verbose_name="Capacité maximale de billets")
    categorie = models.CharField(max_length=50, choices=CATEGORIE_CHOICES, default='Concert & Musique')
    theme_billet = models.CharField(
        max_length=30,
        choices=THEME_BILLET_CHOICES,
        default='ROYAL_GOLD',
        verbose_name="Design exclusif du billet"
    )
    est_populaire = models.BooleanField(default=True)
    cree_par = models.ForeignKey(
        Utilisateur,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='evenements_crees'
    )

    # Signature manuscrite de l'organisateur (dessinée au pad avant publication)
    signature_organisateur = models.TextField(
        blank=True,
        null=True,
        help_text="Signature manuscrite encodée en PNG Data URL (fond transparent)"
    )
    signature_nom = models.CharField(max_length=150, blank=True, null=True)
    signature_date = models.DateTimeField(blank=True, null=True)
    signature_hash = models.CharField(max_length=64, blank=True, null=True)

    class Meta:
        ordering = ['date_debut']

    def __str__(self):
        return f"{self.titre} @ {self.lieu.nom}"

    @property
    def est_signe(self):
        return bool(self.signature_organisateur and self.signature_organisateur.startswith('data:image/'))

    @property
    def places_reservees(self):
        return self.billets.filter(statut__in=['VALIDE', 'UTILISE']).count()

    @property
    def places_restantes(self):
        return max(0, (self.capacite_max or 0) - self.places_reservees)

    @property
    def taux_remplissage(self):
        if not self.capacite_max:
            return 0
        return min(100, round((self.places_reservees / self.capacite_max) * 100))

    @property
    def est_complet(self):
        return self.places_restantes <= 0

    @property
    def presque_complet(self):
        return (not self.est_complet) and self.taux_remplissage >= 80

    @property
    def est_en_cours(self):
        now = timezone.now()
        return self.date_debut <= now <= self.date_fin

    @property
    def est_passe(self):
        return self.date_fin < timezone.now()

    def compute_signature_hash(self):
        """Calcule une empreinte cryptographique liant les termes critiques de l'événement à sa signature."""
        sig_digest = hashlib.sha256((self.signature_organisateur or '').encode('utf-8')).hexdigest()[:16]
        ts = int(self.date_debut.timestamp()) if self.date_debut else 0
        prix_norm = f"{float(self.prix or 0):.2f}"
        payload = f"{self.titre}|{self.lieu_id}|{ts}|{prix_norm}|{sig_digest}"
        return hmac.new(
            settings.SECRET_KEY.encode('utf-8'),
            payload.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()

    def sceller_signature(self, user=None):
        if not self.signature_nom and user:
            self.signature_nom = user.nom or user.username
        if not self.signature_date:
            self.signature_date = timezone.now()
        self.signature_hash = self.compute_signature_hash()

    def integrite_valide(self):
        if not self.est_signe or not self.signature_hash:
            return False
        return hmac.compare_digest(self.signature_hash, self.compute_signature_hash())


class Partenaire(models.Model):
    TYPE_ABONNEMENT_CHOICES = (
        ('STANDARD', 'Standard (Gratuit)'),
        ('PREMIUM', 'Premium (Mise en avant + Stats)'),
        ('VIP', 'Partenaire VIP'),
    )

    nom = models.CharField(max_length=150)
    contact_nom = models.CharField(max_length=100)
    email = models.EmailField()
    telephone = models.CharField(max_length=30)
    type_abonnement = models.CharField(max_length=20, choices=TYPE_ABONNEMENT_CHOICES, default='PREMIUM')
    date_debut = models.DateField(default=timezone.now)

    def __str__(self):
        return f"Partenaire: {self.nom} ({self.type_abonnement})"


class OffrePromotion(models.Model):
    lieu = models.ForeignKey(Lieu, on_delete=models.CASCADE, related_name='offres')
    titre = models.CharField(max_length=200)
    description = models.TextField()
    code_promo = models.CharField(max_length=30, blank=True, null=True, help_text="Ex: TUNISSPOT15")
    reduction_pourcentage = models.IntegerField(default=15)
    date_debut = models.DateField(default=timezone.now)
    date_fin = models.DateField()
    est_active = models.BooleanField(default=True)
    cree_par = models.ForeignKey(
        Utilisateur,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='offres_crees'
    )

    class Meta:
        ordering = ['-date_debut']

    def __str__(self):
        return f"{self.titre} (-{self.reduction_pourcentage}%) à {self.lieu.nom}"

    @property
    def jours_restants(self):
        if not self.date_fin:
            return 0
        return (self.date_fin - timezone.localdate()).days

    @property
    def est_expiree(self):
        return bool(self.date_fin and self.date_fin < timezone.localdate())

    @property
    def expire_bientot(self):
        return bool(self.est_active and self.date_fin and 0 <= self.jours_restants <= 3)

    @property
    def est_valide_aujourd_hui(self):
        today = timezone.localdate()
        return bool(self.est_active and self.date_debut <= today <= self.date_fin)


class StatistiqueFiche(models.Model):
    lieu = models.ForeignKey(Lieu, on_delete=models.CASCADE, related_name='statistiques')
    date_stat = models.DateField(default=timezone.now)
    nombre_vues = models.IntegerField(default=0)
    nombre_clics_itineraire = models.IntegerField(default=0)
    nombre_ajouts_favoris = models.IntegerField(default=0)
    nombre_clics_menu = models.IntegerField(default=0)

    class Meta:
        unique_together = ('lieu', 'date_stat')
        ordering = ['-date_stat']

    def __str__(self):
        return f"Stats {self.lieu.nom} au {self.date_stat}"


class ReservationBillet(models.Model):
    STATUT_CHOICES = (
        ('EN_ATTENTE_VERIF', 'En attente de vérification Email'),
        ('CONFIRMEE', 'Confirmée & Billets émis'),
        ('EXPIREE', 'Expirée'),
        ('ANNULEE', 'Annulée'),
    )

    evenement = models.ForeignKey(Evenement, on_delete=models.CASCADE, related_name='reservations')
    utilisateur = models.ForeignKey(
        Utilisateur,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reservations_evenements'
    )
    reference = models.CharField(max_length=24, unique=True, blank=True)
    nom_complet = models.CharField(max_length=150, verbose_name="Nom & Prénom principal")
    email = models.EmailField(verbose_name="Adresse Email")
    telephone = models.CharField(max_length=30, verbose_name="Numéro de téléphone")
    quantite = models.PositiveIntegerField(default=1)
    noms_participants = models.TextField(
        blank=True,
        null=True,
        help_text="Noms des détenteurs (un par ligne) si plusieurs billets"
    )

    # Vérification OTP par Email
    otp_email_code = models.CharField(max_length=6)
    email_verifie = models.BooleanField(default=False)
    otp_expire_at = models.DateTimeField()
    otp_tentatives = models.PositiveIntegerField(default=0)

    statut = models.CharField(max_length=25, choices=STATUT_CHOICES, default='EN_ATTENTE_VERIF')
    email_billet_envoye = models.BooleanField(default=False)
    date_creation = models.DateTimeField(default=timezone.now)
    date_confirmation = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['-date_creation']

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"RES-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.reference} — {self.nom_complet} ({self.evenement.titre})"

    def get_liste_noms_billets(self):
        """Retourne exactement `self.quantite` noms de détenteurs pour la génération des billets."""
        noms = []
        if self.noms_participants:
            noms = [line.strip() for line in self.noms_participants.splitlines() if line.strip()]
        if not noms:
            noms = [self.nom_complet.strip()]
        while len(noms) < self.quantite:
            idx = len(noms) + 1
            noms.append(f"{self.nom_complet.strip()} (Accompagnant #{idx})")
        return noms[:self.quantite]


class Billet(models.Model):
    STATUT_CHOICES = (
        ('VALIDE', 'Valide'),
        ('UTILISE', 'Utilisé (Scanné à l\'entrée)'),
        ('ANNULE', 'Annulé'),
    )

    reservation = models.ForeignKey(ReservationBillet, on_delete=models.CASCADE, related_name='billets')
    evenement = models.ForeignKey(Evenement, on_delete=models.CASCADE, related_name='billets')
    nom_detenteur = models.CharField(max_length=150)
    numero_billet = models.CharField(max_length=24, unique=True, blank=True)
    token_qr = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    hmac_sceau = models.CharField(max_length=64, blank=True)
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default='VALIDE')
    date_emission = models.DateTimeField(default=timezone.now)
    scanne_le = models.DateTimeField(blank=True, null=True)
    scanne_par = models.ForeignKey(
        Utilisateur,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='billets_scannes'
    )

    class Meta:
        ordering = ['id']

    def compute_hmac(self):
        payload = f"{self.token_qr}|{self.evenement_id}|{self.nom_detenteur}|{self.evenement.signature_hash or ''}"
        return hmac.new(
            settings.SECRET_KEY.encode('utf-8'),
            payload.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()

    def save(self, *args, **kwargs):
        if not self.numero_billet:
            self.numero_billet = f"TS-{timezone.now().year}-{uuid.uuid4().hex[:6].upper()}"
        if not self.hmac_sceau:
            self.hmac_sceau = self.compute_hmac()
        super().save(*args, **kwargs)

    def verifier_authenticite(self):
        return hmac.compare_digest(self.hmac_sceau, self.compute_hmac())

    @property
    def sceau_court(self):
        return f"#{self.hmac_sceau[:8].upper()}"

    def __str__(self):
        return f"{self.numero_billet} — {self.nom_detenteur}"
