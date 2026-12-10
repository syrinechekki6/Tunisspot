from django.urls import path
from . import views

app_name = 'itineraries'

urlpatterns = [
    path('', views.itinerary_list, name='itinerary_list'),
    path('admin/', views.itinerary_admin_dashboard, name='itinerary_admin_dashboard'),
    path('admin/export-pdf/', views.itinerary_export_bulk_pdf, name='itinerary_export_bulk_pdf'),
    path('generateur/', views.generator, name='generator'),
    path('generateur/enregistrer/', views.generator_save, name='generator_save'),
    path('creer/', views.itinerary_create, name='itinerary_create'),
    path('<int:pk>/modifier/', views.itinerary_edit, name='itinerary_edit'),
    path('<int:pk>/supprimer/', views.itinerary_delete, name='itinerary_delete'),
    path('<int:pk>/optimiser/', views.itinerary_optimize, name='itinerary_optimize'),
    path('<int:pk>/corriger/', views.itinerary_fix_anomaly, name='itinerary_fix_anomaly'),
    path('creer-avec/<int:spot_id>/', views.create_with_spot, name='create_with_spot'),
    path('ajouter-spot/<int:spot_id>/', views.add_favorite_to_itinerary, name='add_favorite_to_itinerary'),
    path('ajouter-evenement/<int:event_id>/', views.add_event_to_itinerary, name='add_event_to_itinerary'),
    path('mes-itineraires/', views.my_itineraries, name='my_itineraries'),
    path('partage/<str:lien_partage>/', views.itinerary_detail, name='itinerary_detail'),
    path('partage/<str:lien_partage>/pdf/', views.itinerary_export_pdf, name='itinerary_export_pdf'),
    path('partage/<str:lien_partage>/ics/', views.itinerary_export_ics, name='itinerary_export_ics'),
    path('<int:itineraire_id>/etapes/ajouter/', views.etape_add, name='etape_add'),
    path('etapes/<int:pk>/deplacer/<str:direction>/', views.etape_move, name='etape_move'),
    path('etapes/<int:pk>/supprimer/', views.etape_delete, name='etape_delete'),
    
    # Favoris
    path('favoris/', views.favoris, name='favoris'),
    path('favoris/<int:liste_id>/convertir/', views.favoris_to_itinerary, name='favoris_to_itinerary'),
    path('favoris/toggle/<int:spot_id>/', views.toggle_favorite, name='toggle_favorite'),

    # Sorties de Groupe
    path('groupes/', views.group_trips, name='group_trips'),
    path('groupes/<str:code>/', views.group_trip_detail, name='group_trip_detail'),
    path('propositions/<int:prop_id>/voter/', views.vote_proposition, name='vote_proposition'),
]
