from django.contrib import admin
from .models import Evenement, Partenaire, OffrePromotion, StatistiqueFiche, ReservationBillet, Billet


@admin.register(Evenement)
class EvenementAdmin(admin.ModelAdmin):
    list_display = ('titre', 'lieu', 'date_debut', 'prix', 'capacite_max', 'theme_billet', 'est_signe', 'est_populaire')
    list_filter = ('categorie', 'theme_billet', 'est_populaire')


@admin.register(Partenaire)
class PartenaireAdmin(admin.ModelAdmin):
    list_display = ('nom', 'contact_nom', 'email', 'type_abonnement', 'date_debut')


@admin.register(OffrePromotion)
class OffrePromotionAdmin(admin.ModelAdmin):
    list_display = ('titre', 'lieu', 'code_promo', 'reduction_pourcentage', 'date_fin', 'est_active')
    list_filter = ('est_active',)


@admin.register(StatistiqueFiche)
class StatistiqueFicheAdmin(admin.ModelAdmin):
    list_display = ('lieu', 'date_stat', 'nombre_vues', 'nombre_clics_itineraire', 'nombre_ajouts_favoris', 'nombre_clics_menu')


@admin.register(ReservationBillet)
class ReservationBilletAdmin(admin.ModelAdmin):
    list_display = ('reference', 'evenement', 'nom_complet', 'email', 'telephone', 'quantite', 'email_verifie', 'statut')
    list_filter = ('statut', 'email_verifie')
    search_fields = ('reference', 'nom_complet', 'email', 'telephone')


@admin.register(Billet)
class BilletAdmin(admin.ModelAdmin):
    list_display = ('numero_billet', 'nom_detenteur', 'evenement', 'statut', 'date_emission', 'scanne_le')
    list_filter = ('statut', 'evenement')
    search_fields = ('numero_billet', 'nom_detenteur', 'token_qr')
