import os
from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.tokens import default_token_generator
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from . import emails
from .journal import journaliser
from .limites import connexion_bloquee, demandes_mdp_compte_depassees
from .models import Utilisateur, Preference

def validate_photo_file(photo):
    if not photo:
        return photo
    # Max size 2 Mo (2 * 1024 * 1024 octets)
    max_size = 2 * 1024 * 1024
    if photo.size > max_size:
        raise forms.ValidationError("La taille de l'image ne doit pas dépasser 2 Mo.")
    # Extension validation
    ext = os.path.splitext(photo.name)[1].lower()
    if ext not in ['.jpg', '.jpeg', '.png', '.webp']:
        raise forms.ValidationError("Format d'image non supporté. Veuillez utiliser un fichier JPG, PNG ou WEBP.")
    return photo

def validate_unique_email(email, exclude_pk=None):
    """Un email = un compte (également imposé par la contrainte UNIQUE du schéma Oracle)."""
    email = (email or '').strip()
    if email and Utilisateur.objects.filter(email__iexact=email).exclude(pk=exclude_pk).exists():
        raise forms.ValidationError("Cette adresse e-mail est déjà associée à un autre compte.")
    return email


class ConnexionForm(AuthenticationForm):
    """Explique la suspension, mais seulement à la personne qui connaît le mot de passe."""

    def clean(self):
        if connexion_bloquee(self.request, self.cleaned_data.get('username')):
            raise forms.ValidationError(
                "Trop de tentatives de connexion. Réessayez dans 15 minutes ou réinitialisez votre mot de passe.", code='bloque')
        return super().clean()

    def get_invalid_login_error(self):
        user = Utilisateur.objects.filter(username=self.cleaned_data.get('username')).first()
        if user and not user.is_active and user.check_password(self.cleaned_data.get('password') or ''):
            if user.statut_compte == 'SUSPENDU':
                message = f"Votre compte est suspendu. Motif : {user.suspension_motif or 'non précisé'}."
                if user.suspension_fin:
                    message += f" Fin de la suspension : {timezone.localtime(user.suspension_fin):%d/%m/%Y à %H:%M}."
                return forms.ValidationError(message, code='inactive')
            return forms.ValidationError("Ce compte n'est plus actif. Contactez l'administration.", code='inactive')
        return super().get_invalid_login_error()


CLASSE_CHAMP = 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500'


class MotDePasseOublieForm(PasswordResetForm):
    """Recherche du compte et jeton : mécanismes standards de Django. Seuls le lien et l'envoi sont adaptés."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].widget.attrs.update({'class': CLASSE_CHAMP, 'placeholder': 'exemple@email.com', 'autofocus': True})

    def save(self, request):
        for user in self.get_users(self.cleaned_data['email']):
            if demandes_mdp_compte_depassees(user):
                continue
            journaliser('MDP_LIEN', user=user, request=request)
            chemin = reverse('users:mdp_reinitialiser', args=[
                urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)])
            emails.envoyer_en_arriere_plan(emails.construire(
                'mot_de_passe', 'TunisSpot - Réinitialisation de votre mot de passe', user.email,
                {'user': user, 'lien': emails.base_site(request) + chemin, 'minutes': settings.PASSWORD_RESET_TIMEOUT // 60}))


class NouveauMotDePasseForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for champ in self.fields.values():
            champ.widget.attrs['class'] = CLASSE_CHAMP


class ActionCompteForm(forms.Form):
    """Action d'administration sur un ou plusieurs comptes."""
    ACTIONS = (
        ('suspendre', 'Suspendre'),
        ('reactiver', 'Réactiver'),
        ('archiver', 'Archiver'),
        ('role', 'Changer le rôle'),
    )
    action = forms.ChoiceField(choices=ACTIONS)
    motif = forms.CharField(max_length=300, required=False)
    fin = forms.DateTimeField(required=False)
    role = forms.ChoiceField(choices=(('', ''),) + Utilisateur.ROLE_CHOICES, required=False)


class GoutsForm(forms.ModelForm):
    class Meta:
        model = Preference
        fields = ['description_libre']
        widgets = {'description_libre': forms.Textarea(attrs={
            'rows': 4, 'maxlength': 1000,
            'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
            'placeholder': "Ex : J'adore les cafés calmes avec vue sur la mer, je suis végétarien et je ne veux pas dépasser 40 dinars.",
        })}


class InscriptionForm(UserCreationForm):
    INSCRIPTION_ROLE_CHOICES = (
        ('VISITEUR', 'Visiteur (Découverte, Avis, Favoris)'),
        ('PROPRIETAIRE', 'Établissement (Gestionnaire de lieu & Menu)'),
    )

    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={
            'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
            'autocomplete': 'off',
            'placeholder': 'exemple@email.com'
        })
    )
    role = forms.ChoiceField(
        choices=INSCRIPTION_ROLE_CHOICES,
        initial='VISITEUR',
        widget=forms.Select(attrs={
            'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
            'autocomplete': 'off'
        })
    )
    nom = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
            'placeholder': 'Votre nom complet',
            'autocomplete': 'off'
        })
    )
    photo_profil = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-teal-50 file:text-teal-700 hover:file:bg-teal-100',
            'accept': '.jpg,.jpeg,.png,.webp'
        })
    )

    class Meta:
        model = Utilisateur
        fields = ['username', 'nom', 'email', 'role', 'langue', 'photo_profil']
        widgets = {
            'username': forms.TextInput(attrs={
                'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
                'autocomplete': 'off',
                'placeholder': 'Identifiant unique'
            }),
            'langue': forms.Select(attrs={
                'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
                'autocomplete': 'off'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'password1' in self.fields:
            self.fields['password1'].widget.attrs.update({
                'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
                'autocomplete': 'new-password',
                'placeholder': '••••••••'
            })
            self.fields['password1'].help_text = ''
        if 'password2' in self.fields:
            self.fields['password2'].widget.attrs.update({
                'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:border-teal-500',
                'autocomplete': 'new-password',
                'placeholder': '••••••••'
            })
            self.fields['password2'].help_text = ''

    def save(self, commit=True):
        self.instance.email_verifie = False  # la preuve viendra du lien envoyé par email
        return super().save(commit)

    def clean_email(self):
        return validate_unique_email(self.cleaned_data.get('email'))

    def clean_photo_profil(self):
        return validate_photo_file(self.cleaned_data.get('photo_profil'))


class ProfilUpdateForm(forms.ModelForm):
    photo_profil = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-teal-50 file:text-teal-700 hover:file:bg-teal-100',
            'accept': '.jpg,.jpeg,.png,.webp'
        })
    )

    class Meta:
        model = Utilisateur
        fields = ['nom', 'email', 'telephone', 'langue', 'photo_profil']
        widgets = {
            'nom': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'email': forms.EmailInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'telephone': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'langue': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
        }

    @property
    def adresse_changee(self):
        return (self.initial.get('email') or '').lower() != (self.cleaned_data.get('email') or '').lower()

    def save(self, commit=True):
        if self.adresse_changee:
            self.instance.email_verifie = False
        return super().save(commit)

    def clean_email(self):
        return validate_unique_email(self.cleaned_data.get('email'), exclude_pk=self.instance.pk)

    def clean_photo_profil(self):
        return validate_photo_file(self.cleaned_data.get('photo_profil'))


class PreferenceForm(forms.ModelForm):
    class Meta:
        model = Preference
        fields = ['budget_max', 'ambiances', 'regimes']
        widgets = {
            'budget_max': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'ambiances': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'romantique,terrasse,calme,vue_mer'}),
            'regimes': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'halal,vegetarien'}),
        }
