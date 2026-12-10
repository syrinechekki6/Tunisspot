"""Exports CSV et PDF des listes de transport."""
import csv

from django.http import HttpResponse

from users.exports import _Document


def _cellule(valeur):
    # Évite qu'un tableur interprète une saisie comme une formule
    if isinstance(valeur, str) and len(valeur) > 1 and valeur.startswith(('=', '+', '-', '@')):
        return "'" + valeur
    return valeur


def reponse_csv(fichier, entetes, lignes):
    reponse = HttpResponse(content_type='text/csv; charset=utf-8')
    reponse['Content-Disposition'] = f'attachment; filename="{fichier}.csv"'
    reponse.write('﻿')
    redacteur = csv.writer(reponse, delimiter=';')
    redacteur.writerow(entetes)
    redacteur.writerows([_cellule(v) for v in ligne] for ligne in lignes)
    return reponse


def reponse_pdf(fichier, titre, entetes, lignes, proportions, criteres, auteur):
    doc = _Document(titre, auteur, paysage=True)
    resume = ' | '.join(f'{libelle} : {valeur}' for libelle, valeur in criteres)
    doc.elements.append(doc.p(f'{len(lignes)} résultat(s) - {resume}'))
    if lignes:
        doc.tableau(entetes, lignes, proportions)
    else:
        doc.elements.append(doc.p('Aucun résultat pour ces critères.'))
    reponse = HttpResponse(doc.octets(), content_type='application/pdf')
    reponse['Content-Disposition'] = f'attachment; filename="{fichier}.pdf"'
    return reponse
