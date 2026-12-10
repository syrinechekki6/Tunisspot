import base64
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from users.permissions import email_verifie_requis
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    EvenementForm,
    OffrePromotionForm,
    ReservationBilletForm,
    VerificationOTPForm,
)
from .models import Billet, Evenement, OffrePromotion, ReservationBillet
from .services import (
    build_event_details_pdf,
    build_ticket_pdf,
    compute_event_engagement_score,
    generate_otp_code,
    generate_qr_png_bytes,
    get_events_and_offers_analytics,
    send_j_minus_1_reminders,
    send_otp_email,
    send_tickets_by_email,
    sync_expired_offres,
    valider_et_appliquer_code_promo,
)


def user_can_manage_event(user, ev):
    if not user.is_authenticated:
        return False
    if user.is_staff or getattr(user, 'role', '') == 'ADMIN':
        return True
    return ev.cree_par_id == user.id


def user_can_manage_offre(user, off):
    if not user.is_authenticated:
        return False
    if user.is_staff or getattr(user, 'role', '') == 'ADMIN':
        return True
    return off.cree_par_id == user.id


def _get_user_confirmed_reservations(request, evenement=None):
    """Retourne les réservations confirmées accessibles à ce visiteur (compte ou session)."""
    session_refs = request.session.get('confirmed_reservations', [])
    q = Q(reference__in=session_refs) if session_refs else Q(pk__in=[])
    if request.user.is_authenticated:
        q = q | Q(utilisateur=request.user)
        if request.user.email and request.user.email_verifie:  # sinon on verrait les billets d'un tiers
            q = q | Q(email__iexact=request.user.email)
    qs = ReservationBillet.objects.filter(statut='CONFIRMEE').filter(q).distinct()
    if evenement is not None:
        qs = qs.filter(evenement=evenement)
    return qs


def event_list(request):
    sync_expired_offres()
    now = timezone.now()
    today = timezone.localdate()
    filtre = request.GET.get('filtre', 'tous')
    cat = (request.GET.get('categorie') or '').strip()
    query = (request.GET.get('q') or '').strip()
    prix_max = (request.GET.get('prix_max') or '').strip()
    tri = request.GET.get('tri', 'populaire')
    tri_offre = request.GET.get('tri_offre', 'reduction_desc')

    events_qs = Evenement.objects.all().select_related('lieu', 'lieu__quartier', 'cree_par')

    if filtre == 'a_venir':
        events_qs = events_qs.filter(date_fin__gte=now)
    elif filtre == 'en_cours':
        events_qs = events_qs.filter(date_debut__lte=now, date_fin__gte=now)
    elif filtre == 'gratuits':
        events_qs = events_qs.filter(prix=0)
    elif filtre == 'mes_evenements' and request.user.is_authenticated:
        events_qs = events_qs.filter(cree_par=request.user)

    if cat:
        events_qs = events_qs.filter(categorie=cat)

    if query:
        events_qs = events_qs.filter(
            Q(titre__icontains=query)
            | Q(description__icontains=query)
            | Q(lieu__nom__icontains=query)
            | Q(lieu__quartier__nom__icontains=query)
            | Q(categorie__icontains=query)
        ).distinct()

    if prix_max:
        try:
            events_qs = events_qs.filter(prix__lte=float(prix_max))
        except ValueError:
            prix_max = ''

    # Tri SQL simple, puis tris calculés en Python si nécessaire
    if tri == 'date_asc':
        events_qs = events_qs.order_by('date_debut')
    elif tri == 'date_desc':
        events_qs = events_qs.order_by('-date_debut')
    elif tri == 'prix_asc':
        events_qs = events_qs.order_by('prix', 'date_debut')
    elif tri == 'prix_desc':
        events_qs = events_qs.order_by('-prix', 'date_debut')
    else:
        events_qs = events_qs.order_by('-est_populaire', '-date_debut')

    events = list(events_qs)
    if filtre == 'disponibles':
        events = [ev for ev in events if ev.date_fin >= now and not ev.est_complet]

    for ev in events:
        ev.engagement_score = compute_event_engagement_score(ev)

    if tri == 'remplissage':
        events.sort(key=lambda e: (-e.taux_remplissage, e.date_debut))
    elif tri == 'engagement':
        events.sort(key=lambda e: (-e.engagement_score, e.date_debut))

    if request.user.is_authenticated:
        offres_qs = OffrePromotion.objects.filter(
            Q(est_active=True, date_debut__lte=today, date_fin__gte=today) | Q(cree_par=request.user)
        ).select_related('lieu', 'lieu__quartier').distinct()
    else:
        offres_qs = OffrePromotion.objects.filter(
            est_active=True,
            date_debut__lte=today,
            date_fin__gte=today,
        ).select_related('lieu', 'lieu__quartier')

    if query:
        offres_qs = offres_qs.filter(
            Q(titre__icontains=query)
            | Q(description__icontains=query)
            | Q(code_promo__icontains=query)
            | Q(lieu__nom__icontains=query)
        ).distinct()

    if tri_offre == 'expiration_asc':
        offres_qs = offres_qs.order_by('date_fin', '-reduction_pourcentage')
    else:
        offres_qs = offres_qs.order_by('-reduction_pourcentage', 'date_fin')

    confirmed_map = {}
    for res in _get_user_confirmed_reservations(request).order_by('-date_confirmation'):
        if res.evenement_id not in confirmed_map:
            confirmed_map[res.evenement_id] = res.reference

    for ev in events:
        ev.user_reservation_ref = confirmed_map.get(ev.id)

    analytics = get_events_and_offers_analytics(events_qs=events_qs, offres_qs=offres_qs)

    return render(request, 'events/event_list.html', {
        'events': events,
        'offres': offres_qs,
        'categories': Evenement.CATEGORIE_CHOICES,
        'selected_cat': cat,
        'filtre': filtre,
        'query': query,
        'prix_max': prix_max,
        'selected_tri': tri,
        'selected_tri_offre': tri_offre,
        'analytics': analytics,
        'now': now,
    })


def event_detail(request, pk):
    """Page visiteur détaillée d'un événement + Fiche de réservation de billet avec double OTP."""
    sync_expired_offres()
    today = timezone.localdate()
    ev = get_object_or_404(
        Evenement.objects.select_related('lieu', 'lieu__quartier', 'cree_par'),
        pk=pk
    )
    active_offres = ev.lieu.offres.filter(
        est_active=True,
        date_debut__lte=today,
        date_fin__gte=today,
    ).order_by('-reduction_pourcentage')
    can_manage = user_can_manage_event(request.user, ev)
    engagement_score = compute_event_engagement_score(ev)

    code_promo_input = (request.GET.get('code_promo') or request.POST.get('code_promo') or '').strip()
    promo_result = None
    if code_promo_input:
        try:
            qte_preview = int(request.GET.get('quantite') or request.POST.get('quantite') or 1)
        except (TypeError, ValueError):
            qte_preview = 1
        promo_result = valider_et_appliquer_code_promo(ev.lieu, code_promo_input, ev.prix, qte_preview)

    user_reservations = list(
        _get_user_confirmed_reservations(request, evenement=ev).prefetch_related('billets').order_by('-date_confirmation')
    )
    has_unlocked_access = bool(user_reservations) or can_manage

    if request.method == 'POST':
        form = ReservationBilletForm(request.POST)
        if ev.est_complet:
            messages.error(request, "Désolé, cet événement est complet — plus aucun billet disponible.")
        elif form.is_valid():
            quantite = form.cleaned_data['quantite']
            if quantite > ev.places_restantes:
                messages.error(
                    request,
                    f"Il ne reste que {ev.places_restantes} place(s) disponible(s) pour cet événement."
                )
            else:
                res = form.save(commit=False)
                res.evenement = ev
                if request.user.is_authenticated:
                    res.utilisateur = request.user
                res.otp_email_code = generate_otp_code()
                res.otp_expire_at = timezone.now() + timedelta(minutes=15)
                res.save()

                email_res = send_otp_email(res)

                if not email_res.get('ok'):
                    messages.error(
                        request,
                        f"Le code n'a pas pu être envoyé à {res.email}. Utilisez « Renvoyer le code » pour réessayer."
                    )
                elif getattr(settings, 'EMAIL_IS_REAL_SMTP', False):
                    messages.success(
                        request,
                        f"Un code de vérification vient d'être envoyé par Email à {res.email}."
                    )
                else:
                    messages.info(
                        request,
                        f"Mode Test Local actif (SMTP non configuré) : utilisez le code affiché ci-dessous pour {res.email}."
                    )
                return redirect('events:reservation_verify_otp', reference=res.reference)
    else:
        initial = {}
        if request.user.is_authenticated:
            initial = {
                'nom_complet': request.user.nom or request.user.get_full_name() or request.user.username,
                'email': request.user.email or '',
                'telephone': request.user.telephone or '',
            }
        form = ReservationBilletForm(initial=initial)

    # Le QR Code & PDF ne sont disponibles sur le site QU'APRÈS réservation + vérification SMS/Email (ou pour l'organisateur)
    unlocked_billets = []
    if user_reservations:
        for b in user_reservations[0].billets.all():
            qr_url = request.build_absolute_uri(reverse('events:qr_landing', kwargs={'token': b.token_qr}))
            unlocked_billets.append({
                'billet': b,
                'qr_b64': base64.b64encode(generate_qr_png_bytes(qr_url)).decode('ascii'),
            })

    return render(request, 'events/event_detail.html', {
        'event': ev,
        'form': form,
        'active_offres': active_offres,
        'can_manage': can_manage,
        'engagement_score': engagement_score,
        'code_promo_input': code_promo_input,
        'promo_result': promo_result,
        'has_unlocked_access': has_unlocked_access,
        'user_reservation': user_reservations[0] if user_reservations else None,
        'unlocked_billets': unlocked_billets,
    })


@login_required
@require_POST
def event_send_reminders(request, pk):
    """Déclenche l'envoi des rappels J-1 aux participants confirmés d'un événement."""
    ev = get_object_or_404(Evenement, pk=pk)
    if not user_can_manage_event(request.user, ev):
        messages.error(request, "Vous n'avez pas l'autorisation d'envoyer des rappels pour cet événement.")
        return redirect('events:event_detail', pk=ev.pk)

    res = send_j_minus_1_reminders(evenement=ev)
    messages.success(
        request,
        f"Rappels traités : {res['sent_emails']} email(s) et {res['sent_notifs']} notification(s) envoyés "
        f"({res['skipped']} déjà notifié(s))."
    )
    return redirect('events:event_detail', pk=ev.pk)


def reservation_verify_otp(request, reference):
    """Étape 2 : Saisie du code OTP reçu par Email avant émission et envoi du billet PDF."""
    res = get_object_or_404(
        ReservationBillet.objects.select_related('evenement', 'evenement__lieu'),
        reference=reference
    )
    ev = res.evenement

    if res.statut == 'CONFIRMEE':
        return redirect('events:reservation_success', reference=res.reference)

    if timezone.now() > res.otp_expire_at:
        res.statut = 'EXPIREE'
        res.save(update_fields=['statut'])

    if request.method == 'POST' and res.statut == 'EN_ATTENTE_VERIF':
        form = VerificationOTPForm(request.POST)
        if form.is_valid():
            code_email = form.cleaned_data['code_email'].strip()
            res.otp_tentatives += 1

            if res.otp_tentatives > 8:
                res.statut = 'EXPIREE'
                res.save(update_fields=['otp_tentatives', 'statut'])
                messages.error(request, "Nombre maximum de tentatives dépassé. Veuillez renvoyer un nouveau code.")
            else:
                if code_email == res.otp_email_code:
                    with transaction.atomic():
                        ev_locked = Evenement.objects.select_for_update().get(pk=ev.pk)
                        if res.quantite > ev_locked.places_restantes:
                            messages.error(request, "Les dernières places viennent d'être réservées par un autre visiteur.")
                            return redirect('events:event_detail', pk=ev.pk)

                        res.email_verifie = True
                        res.statut = 'CONFIRMEE'
                        res.date_confirmation = timezone.now()
                        res.save()

                        for holder_name in res.get_liste_noms_billets():
                            Billet.objects.create(
                                reservation=res,
                                evenement=ev_locked,
                                nom_detenteur=holder_name,
                            )

                    email_status = send_tickets_by_email(res, request=request)
                    confirmed_refs = request.session.get('confirmed_reservations', [])
                    if res.reference not in confirmed_refs:
                        confirmed_refs.append(res.reference)
                        request.session['confirmed_reservations'] = confirmed_refs
                        request.session.modified = True

                    if email_status.get('ok'):
                        messages.success(
                            request,
                            f"Vérification Email réussie ! Vos {res.quantite} billet(s) PDF ont été envoyés à {res.email}."
                        )
                    else:
                        messages.warning(
                            request,
                            "Réservation confirmée ! Vous pouvez télécharger vos billets PDF ci-dessous."
                        )
                    return redirect('events:reservation_success', reference=res.reference)
                else:
                    res.save(update_fields=['otp_tentatives'])
                    form.add_error('code_email', "Code Email incorrect.")
    else:
        form = VerificationOTPForm()

    show_dev_preview = settings.DEBUG and not getattr(settings, 'EMAIL_IS_REAL_SMTP', False)

    return render(request, 'events/reservation_verify.html', {
        'reservation': res,
        'event': ev,
        'form': form,
        'show_dev_preview': show_dev_preview,
        'email_is_real': getattr(settings, 'EMAIL_IS_REAL_SMTP', False),
    })


@require_POST
def reservation_resend_otp(request, reference):
    res = get_object_or_404(ReservationBillet, reference=reference)
    if res.statut == 'CONFIRMEE':
        return redirect('events:reservation_success', reference=res.reference)

    res.otp_email_code = generate_otp_code()
    res.otp_expire_at = timezone.now() + timedelta(minutes=15)
    res.otp_tentatives = 0
    res.statut = 'EN_ATTENTE_VERIF'
    res.save()

    send_otp_email(res)
    messages.success(request, f"Un nouveau code de vérification a été envoyé à {res.email}.")
    return redirect('events:reservation_verify_otp', reference=res.reference)


def reservation_success(request, reference):
    """Page de confirmation avec aperçu visuel magnifique des billets émis + téléchargement PDF."""
    res = get_object_or_404(
        ReservationBillet.objects.select_related('evenement', 'evenement__lieu', 'evenement__lieu__quartier', 'evenement__cree_par'),
        reference=reference
    )
    if res.statut != 'CONFIRMEE':
        return redirect('events:reservation_verify_otp', reference=res.reference)

    billets_data = []
    for b in res.billets.all():
        qr_url = request.build_absolute_uri(reverse('events:qr_landing', kwargs={'token': b.token_qr}))
        qr_b64 = base64.b64encode(generate_qr_png_bytes(qr_url)).decode('ascii')
        billets_data.append({
            'billet': b,
            'qr_b64': qr_b64,
            'qr_url': qr_url,
        })

    active_offres = res.evenement.lieu.offres.filter(est_active=True)[:2]

    return render(request, 'events/reservation_success.html', {
        'reservation': res,
        'event': res.evenement,
        'billets_data': billets_data,
        'active_offres': active_offres,
        'email_is_real': getattr(settings, 'EMAIL_IS_REAL_SMTP', False),
    })


@require_POST
def reservation_resend_ticket_email(request, reference):
    res = get_object_or_404(ReservationBillet, reference=reference, statut='CONFIRMEE')
    result = send_tickets_by_email(res, request=request)
    if result.get('ok'):
        messages.success(request, f"Le billet PDF officiel a été renvoyé à {res.email}.")
    else:
        messages.error(request, f"Erreur lors du renvoi : {result.get('error')}")
    return redirect('events:reservation_success', reference=res.reference)


def ticket_pdf_download(request, token):
    """Génère et retourne le Billet PDF Officiel (avec signature + QR + dossier complet)."""
    billet = get_object_or_404(
        Billet.objects.select_related('evenement', 'evenement__lieu', 'evenement__lieu__quartier', 'evenement__cree_par', 'reservation'),
        token_qr=token
    )
    pdf_bytes = build_ticket_pdf(billet, request=request)
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    resp = HttpResponse(pdf_bytes, content_type='application/pdf')
    resp['Content-Disposition'] = f'{disposition}; filename="Billet_{billet.numero_billet}.pdf"'
    return resp


def event_details_pdf(request, pk):
    """Retourne le dossier PDF complet de l'événement uniquement après réservation vérifiée (ou organisateur)."""
    ev = get_object_or_404(
        Evenement.objects.select_related('lieu', 'lieu__quartier', 'cree_par'),
        pk=pk
    )
    has_res = _get_user_confirmed_reservations(request, evenement=ev).exists()
    if not (has_res or user_can_manage_event(request.user, ev)):
        messages.warning(
            request,
            "Le PDF complet et votre QR Code seront débloqués après réservation et vérification par Email."
        )
        return redirect('events:event_detail', pk=ev.pk)

    pdf_bytes = build_event_details_pdf(ev, request=request)
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    resp = HttpResponse(pdf_bytes, content_type='application/pdf')
    resp['Content-Disposition'] = f'{disposition}; filename="Evenement_TunisSpot_{ev.pk}.pdf"'
    return resp


def qr_landing(request, token):
    """
    Point d'entrée universel lorsqu'on scanne le QR Code d'un billet :
    - Si `?format=pdf` : télécharge directement le PDF complet (billet + tous les détails de l'événement).
    - Pour tout visiteur : affiche la vérification d'authenticité + bouton immédiat pour ouvrir/télécharger le PDF complet.
    - Pour l'organisateur / admin connecté : affiche en plus le bouton de validation Check-in à l'entrée !
    """
    billet = get_object_or_404(
        Billet.objects.select_related('evenement', 'evenement__lieu', 'evenement__lieu__quartier', 'evenement__cree_par', 'reservation'),
        token_qr=token
    )
    ev = billet.evenement

    if request.GET.get('format') == 'pdf':
        return ticket_pdf_download(request, token)

    is_organizer = user_can_manage_event(request.user, ev)

    if request.method == 'POST' and is_organizer and request.POST.get('action') == 'checkin':
        if billet.statut == 'VALIDE':
            billet.statut = 'UTILISE'
            billet.scanne_le = timezone.now()
            billet.scanne_par = request.user
            billet.save(update_fields=['statut', 'scanne_le', 'scanne_par'])
            messages.success(request, f"Entrée VALIDÉE pour {billet.nom_detenteur} ({billet.numero_billet}) !")
        elif billet.statut == 'UTILISE':
            messages.warning(request, f"Attention : ce billet a déjà été scanné le {timezone.localtime(billet.scanne_le).strftime('%d/%m/%Y à %H:%M')}.")
        else:
            messages.error(request, "Ce billet est annulé et ne permet pas l'accès.")
        return redirect('events:qr_landing', token=billet.token_qr)

    return render(request, 'events/qr_landing.html', {
        'billet': billet,
        'event': ev,
        'authentic': billet.verifier_authenticite(),
        'event_integrity': ev.integrite_valide(),
        'is_organizer': is_organizer,
    })


@login_required
def event_scanner(request, pk):
    """Interface Guichet Organisateur : Scanner Caméra QR + Contrôle Manuel + Compteur en direct."""
    ev = get_object_or_404(Evenement, pk=pk)
    if not user_can_manage_event(request.user, ev):
        messages.error(request, "Accès réservé à l'organisateur de cet événement ou à l'administrateur.")
        return redirect('events:event_detail', pk=ev.pk)

    billets = ev.billets.select_related('reservation').order_by('-scanne_le', '-date_emission')
    total_emis = billets.filter(statut__in=['VALIDE', 'UTILISE']).count()
    total_scannes = billets.filter(statut='UTILISE').count()

    return render(request, 'events/event_scanner.html', {
        'event': ev,
        'billets': billets,
        'total_emis': total_emis,
        'total_scannes': total_scannes,
    })


@login_required
@require_POST
def event_checkin_api(request, pk):
    """API JSON utilisée par le scanner caméra et la saisie manuelle du guichet."""
    ev = get_object_or_404(Evenement, pk=pk)
    if not user_can_manage_event(request.user, ev):
        return JsonResponse({'status': 'error', 'message': 'Non autorisé.'}, status=403)

    try:
        payload = json.loads(request.body.decode('utf-8'))
    except Exception:
        payload = request.POST

    raw_code = (payload.get('code') or '').strip()
    if not raw_code:
        return JsonResponse({'status': 'error', 'message': 'Code vide.'}, status=400)

    # Extraire le UUID si le QR contient une URL complète `/evenements/qr/<uuid>/`
    token_candidate = raw_code
    if '/qr/' in raw_code:
        token_candidate = raw_code.split('/qr/')[-1].strip('/').split('?')[0]

    billet = Billet.objects.filter(evenement=ev, numero_billet__iexact=raw_code).first()
    if not billet:
        try:
            billet = Billet.objects.filter(evenement=ev, token_qr=uuid.UUID(token_candidate)).first()
        except ValueError:
            billet = None

    if not billet:
        return JsonResponse({
            'status': 'invalid',
            'message': f"Billet introuvable pour cet événement ({raw_code})."
        }, status=404)

    if not billet.verifier_authenticite():
        return JsonResponse({
            'status': 'tampered',
            'message': f"ALERTE FRAUDE : Sceau cryptographique invalide pour {billet.numero_billet}."
        }, status=400)

    if billet.statut == 'ANNULE':
        return JsonResponse({
            'status': 'cancelled',
            'message': f"Billet ANNULÉ ({billet.nom_detenteur})."
        })

    if billet.statut == 'UTILISE':
        scan_time = timezone.localtime(billet.scanne_le).strftime('%d/%m/%Y à %H:%M') if billet.scanne_le else ''
        return JsonResponse({
            'status': 'already_used',
            'message': f"DÉJÀ SCANNÉ le {scan_time} — {billet.nom_detenteur} ({billet.numero_billet}).",
            'holder': billet.nom_detenteur,
            'numero': billet.numero_billet,
        })

    billet.statut = 'UTILISE'
    billet.scanne_le = timezone.now()
    billet.scanne_par = request.user
    billet.save(update_fields=['statut', 'scanne_le', 'scanne_par'])

    total_emis = ev.billets.filter(statut__in=['VALIDE', 'UTILISE']).count()
    total_scannes = ev.billets.filter(statut='UTILISE').count()

    return JsonResponse({
        'status': 'valid',
        'message': f"ACCÈS AUTORISÉ : Bienvenue {billet.nom_detenteur} !",
        'holder': billet.nom_detenteur,
        'numero': billet.numero_billet,
        'total_emis': total_emis,
        'total_scannes': total_scannes,
    })


# CRUD ÉVÉNEMENTS (Avec Signature Manuscrite Obligatoire avant Publication)
@login_required
@email_verifie_requis
def event_create(request):
    if request.method == 'POST':
        form = EvenementForm(request.POST)
        if form.is_valid():
            ev = form.save(commit=False)
            ev.cree_par = request.user
            ev.signature_date = timezone.now()
            if not ev.signature_nom:
                ev.signature_nom = request.user.nom or request.user.username
            ev.sceller_signature(request.user)
            ev.save()
            request.session['saved_signature_png'] = ev.signature_organisateur
            messages.success(
                request,
                f"Événement '{ev.titre}' publié et scellé officiellement avec votre signature !"
            )
            return redirect('events:event_detail', pk=ev.pk)
    else:
        initial = {
            'signature_nom': request.user.nom or request.user.username,
        }
        form = EvenementForm(initial=initial)

    return render(request, 'events/event_form.html', {
        'form': form,
        'title': 'Publier & Signer un événement officiel',
        'saved_signature': request.session.get('saved_signature_png', ''),
        'is_edit': False,
    })


@login_required
@email_verifie_requis
def event_edit(request, pk):
    ev = get_object_or_404(Evenement, pk=pk)
    if not user_can_manage_event(request.user, ev):
        messages.error(request, "Vous n'avez pas l'autorisation de modifier cet événement.")
        return redirect('events:event_list')

    if request.method == 'POST':
        form = EvenementForm(request.POST, instance=ev)
        if form.is_valid():
            saved_ev = form.save(commit=False)
            if not saved_ev.cree_par:
                saved_ev.cree_par = request.user
            saved_ev.signature_date = timezone.now()
            saved_ev.sceller_signature(request.user)
            saved_ev.save()
            messages.success(request, f"L'événement '{saved_ev.titre}' et son sceau de signature ont été mis à jour.")
            return redirect('events:event_detail', pk=saved_ev.pk)
    else:
        form = EvenementForm(instance=ev)

    return render(request, 'events/event_form.html', {
        'form': form,
        'title': f"Modifier {ev.titre}",
        'saved_signature': ev.signature_organisateur or request.session.get('saved_signature_png', ''),
        'is_edit': True,
        'event': ev,
    })


@login_required
def event_delete(request, pk):
    ev = get_object_or_404(Evenement, pk=pk)
    if not user_can_manage_event(request.user, ev):
        messages.error(request, "Vous n'avez pas l'autorisation de supprimer cet événement.")
        return redirect('events:event_list')

    if request.method == 'POST':
        titre = ev.titre
        ev.delete()
        messages.success(request, f"L'événement '{titre}' a été supprimé de la base de données.")
        return redirect('events:event_list')

    return render(request, 'events/event_confirm_delete.html', {'event': ev})


# CRUD OFFRES PROMOTIONNELLES (Ajouter, Modifier, Supprimer)
@login_required
@email_verifie_requis
def offre_create(request):
    if request.method == 'POST':
        form = OffrePromotionForm(request.POST)
        if form.is_valid():
            off = form.save(commit=False)
            off.cree_par = request.user
            if 'est_active' not in request.POST and off.est_active is None:
                off.est_active = True
            off.save()
            messages.success(request, f"L'offre '{off.titre}' a été enregistrée dans la base de données !")
            return redirect('events:event_list')
    else:
        form = OffrePromotionForm(initial={'est_active': True})

    return render(request, 'events/offre_form.html', {'form': form, 'title': 'Créer une offre promotionnelle'})


@login_required
@email_verifie_requis
def offre_edit(request, pk):
    offre = get_object_or_404(OffrePromotion, pk=pk)
    if not user_can_manage_offre(request.user, offre):
        messages.error(request, "Vous n'avez pas l'autorisation de modifier cette offre.")
        return redirect('events:event_list')

    if request.method == 'POST':
        form = OffrePromotionForm(request.POST, instance=offre)
        if form.is_valid():
            saved_off = form.save(commit=False)
            if not saved_off.cree_par:
                saved_off.cree_par = request.user
            saved_off.save()
            messages.success(request, f"L'offre '{saved_off.titre}' a été modifiée dans la base de données.")
            return redirect('events:event_list')
    else:
        form = OffrePromotionForm(instance=offre)

    return render(request, 'events/offre_form.html', {'form': form, 'title': f"Modifier {offre.titre}"})


@login_required
def offre_delete(request, pk):
    offre = get_object_or_404(OffrePromotion, pk=pk)
    if not user_can_manage_offre(request.user, offre):
        messages.error(request, "Vous n'avez pas l'autorisation de supprimer cette offre.")
        return redirect('events:event_list')

    if request.method == 'POST':
        titre = offre.titre
        offre.delete()
        messages.success(request, f"L'offre '{titre}' a été supprimée de la base de données.")
        return redirect('events:event_list')

    return render(request, 'events/offre_confirm_delete.html', {'offre': offre})
