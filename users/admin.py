from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .journal import journaliser
from .models import Utilisateur, Preference, Badge, UserBadge, Notification

@admin.register(Utilisateur)
class UtilisateurAdmin(UserAdmin):
    list_display = ('username', 'nom', 'email', 'role', 'langue', 'points', 'est_guide_local', 'is_staff', 'statut_compte')
    list_filter = ('statut_compte', 'role', 'langue', 'est_guide_local', 'is_staff')
    fieldsets = UserAdmin.fieldsets + (
        ('Informations TunisSpot', {'fields': ('nom', 'telephone', 'langue', 'role', 'avatar_url', 'photo_profil', 'points', 'niveau_confiance', 'est_guide_local')}),
        ('Cycle de vie (géré depuis le Back-Office)', {'fields': ('statut_compte', 'suspension_motif', 'suspension_fin', 'email_verifie', 'email_verifie_le')}),
    )
    # Le statut et is_active doivent rester cohérents : ils ne changent que via users.cycle_vie
    readonly_fields = ('is_active', 'statut_compte', 'suspension_motif', 'suspension_fin', 'email_verifie', 'email_verifie_le')

    def has_delete_permission(self, request, obj=None):
        # L'historique est préservé : seul un compte déjà archivé peut être supprimé
        return bool(obj and obj.statut_compte == 'ARCHIVE') and super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        if change and 'email' in form.changed_data:
            obj.email_verifie = False
        super().save_model(request, obj, form, change)
        if change and 'role' in form.changed_data:
            journaliser('ROLE', user=obj, description=f"Nouveau rôle : {obj.get_role_display()} (admin Django)")

@admin.register(Preference)
class PreferenceAdmin(admin.ModelAdmin):
    list_display = ('user', 'budget_max', 'ambiances', 'regimes')

@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    list_display = ('nom', 'points_requis', 'icone')

@admin.register(UserBadge)
class UserBadgeAdmin(admin.ModelAdmin):
    list_display = ('user', 'badge', 'date_obtention')

@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('user', 'titre', 'date_envoi', 'est_lue')
    list_filter = ('est_lue',)
