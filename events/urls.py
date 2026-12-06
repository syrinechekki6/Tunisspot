from django.urls import path
from . import views

app_name = 'events'

urlpatterns = [
    path('', views.event_list, name='event_list'),
    path('nouveau/', views.event_create, name='event_create'),
    path('<int:pk>/', views.event_detail, name='event_detail'),
    path('<int:pk>/modifier/', views.event_edit, name='event_edit'),
    path('<int:pk>/supprimer/', views.event_delete, name='event_delete'),
    path('<int:pk>/pdf-programme/', views.event_details_pdf, name='event_details_pdf'),

    # Réservation visiteur + Double Vérification OTP (SMS + Email)
    path('reservation/<str:reference>/verifier/', views.reservation_verify_otp, name='reservation_verify_otp'),
    path('reservation/<str:reference>/renvoyer-otp/', views.reservation_resend_otp, name='reservation_resend_otp'),
    path('reservation/<str:reference>/confirmee/', views.reservation_success, name='reservation_success'),
    path('reservation/<str:reference>/renvoyer-email/', views.reservation_resend_ticket_email, name='reservation_resend_ticket_email'),

    # Billet PDF & QR Code Intelligent (PDF Public + Contrôle d'entrée)
    path('billet/<uuid:token>/pdf/', views.ticket_pdf_download, name='ticket_pdf_download'),
    path('qr/<uuid:token>/', views.qr_landing, name='qr_landing'),

    # Scanner Caméra Organisateur
    path('<int:pk>/scanner/', views.event_scanner, name='event_scanner'),
    path('<int:pk>/check-in-api/', views.event_checkin_api, name='event_checkin_api'),
    path('<int:pk>/rappels-j1/', views.event_send_reminders, name='event_send_reminders'),

    # Offres
    path('offres/nouvelle/', views.offre_create, name='offre_create'),
    path('offres/<int:pk>/modifier/', views.offre_edit, name='offre_edit'),
    path('offres/<int:pk>/supprimer/', views.offre_delete, name='offre_delete'),
]
