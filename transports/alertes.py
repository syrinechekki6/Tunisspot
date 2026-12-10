"""Alertes de perturbation : prévient les usagers qui suivent la ligne ou la station touchée."""
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from users.models import Notification, Utilisateur


def destinataires(perturbation):
    """Usagers actifs abonnés à la station, à sa ligne, ou à la ligne perturbée."""
    ligne_id = perturbation.ligne_id or (perturbation.station.ligne_id if perturbation.station_id else None)
    condition = Q()
    if ligne_id:
        condition |= Q(abonnements_transport__ligne_id=ligne_id)
    if perturbation.station_id:
        condition |= Q(abonnements_transport__station_id=perturbation.station_id)
    if not condition:
        return Utilisateur.objects.none()
    return Utilisateur.objects.filter(condition, is_active=True).distinct()


def _lien(perturbation):
    if perturbation.station_id:
        return f"{reverse('transports:departs')}?station={perturbation.station_id}"
    return reverse('transports:ligne_analyse', args=[perturbation.ligne_id])


def notifier(perturbation, levee=False):
    """Envoie une notification à chaque abonné concerné ; retourne le nombre d'usagers prévenus."""
    if levee:
        titre = f"Fin de perturbation : {perturbation.concerne()}"
        message = f"{perturbation.get_type_display()} levée. Le trafic reprend normalement."
    else:
        titre = f"{perturbation.get_type_display()} : {perturbation.concerne()}"
        debut = timezone.localtime(perturbation.debut)
        message = perturbation.motif
        if perturbation.type == 'RETARD':
            message += f" Retard moyen : {perturbation.retard_minutes} min."
        message += f" Depuis le {debut:%d/%m à %H:%M}" if debut <= timezone.localtime() else f" À partir du {debut:%d/%m à %H:%M}"
        message += f", fin prévue le {timezone.localtime(perturbation.fin):%d/%m à %H:%M}." if perturbation.fin else "."
    lien = _lien(perturbation)
    usagers = list(destinataires(perturbation))
    for usager in usagers:
        Notification.envoyer(usager, titre, message, lien)
    return len(usagers)
