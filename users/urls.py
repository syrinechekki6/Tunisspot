from django.urls import path
from . import compte_views, views

app_name = 'users'

urlpatterns = [
    path('register/', views.user_register, name='register'),
    path('login/', views.user_login, name='login'),
    path('logout/', views.user_logout, name='logout'),
    path('profil/', views.profile_view, name='profil'),
    path('notifications/', views.notifications_view, name='notifications'),
    path('verification/', compte_views.verification_attente, name='verification_attente'),
    path('verification/renvoyer/', compte_views.verification_renvoyer, name='verification_renvoyer'),
    path('verification/<str:jeton>/', compte_views.verifier_email, name='verifier_email'),
    path('mot-de-passe/oublie/', compte_views.MotDePasseOublie.as_view(), name='mdp_oublie'),
    path('mot-de-passe/oublie/envoye/', compte_views.MotDePasseOublieEnvoye.as_view(), name='mdp_oublie_envoye'),
    path('mot-de-passe/reinitialiser/termine/', compte_views.MotDePasseTermine.as_view(), name='mdp_termine'),
    path('mot-de-passe/reinitialiser/<uidb64>/<token>/', compte_views.MotDePasseReinitialiser.as_view(), name='mdp_reinitialiser'),
    path('securite/', views.securite_view, name='securite'),
    path('securite/deconnecter/', views.fermer_sessions_view, name='fermer_sessions'),
    path('securite/deconnecter/<int:fiche_id>/', views.fermer_sessions_view, name='fermer_session'),
    path('recommandations/', views.recommandations_view, name='recommandations'),
    path('recommandations/retirer/', views.retirer_gout_view, name='retirer_gout'),
]
