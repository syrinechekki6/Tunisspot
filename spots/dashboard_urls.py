from django.urls import path
from users import admin_views
from . import dashboard_views

app_name = 'dashboard'

urlpatterns = [
    path('admin/', dashboard_views.admin_dashboard, name='admin_dashboard'),
    path('admin/utilisateurs/', admin_views.admin_users, name='admin_users'),
    path('admin/utilisateurs/export-pdf/', admin_views.admin_users_pdf, name='admin_users_pdf'),
    path('admin/utilisateurs/action-groupee/', admin_views.admin_users_groupe, name='admin_users_groupe'),
    path('admin/utilisateurs/analyse-risque/', admin_views.admin_risques_calculer, name='admin_risques_calculer'),
    path('admin/utilisateurs/journal/', admin_views.admin_journal, name='admin_journal'),
    path('admin/utilisateurs/<int:user_id>/', admin_views.admin_user_detail, name='admin_user_detail'),
    path('admin/utilisateurs/<int:user_id>/action/', admin_views.admin_user_action, name='admin_user_action'),
    path('admin/utilisateurs/<int:user_id>/permissions/', admin_views.admin_user_permissions, name='admin_user_permissions'),
    path('admin/utilisateurs/<int:user_id>/export-pdf/', admin_views.admin_user_pdf, name='admin_user_pdf'),
    path('admin/utilisateurs/<int:user_id>/supprimer/', admin_views.admin_user_delete, name='admin_user_delete'),
    path('moderer-avis/<int:avis_id>/<str:action>/', dashboard_views.moderer_avis, name='moderer_avis'),
    path('moderer-photo/<int:photo_id>/<str:action>/', dashboard_views.moderer_photo, name='moderer_photo'),
    path('traiter-revendication/<int:rev_id>/<str:action>/', dashboard_views.traiter_revendication, name='traiter_revendication'),
    path('valider-lieu/<int:lieu_id>/<str:action>/', dashboard_views.admin_valider_lieu, name='admin_valider_lieu'),
    path('pro/', dashboard_views.owner_dashboard, name='owner_dashboard'),
]
