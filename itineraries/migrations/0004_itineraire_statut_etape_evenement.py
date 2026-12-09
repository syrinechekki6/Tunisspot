# Generated manually for Gestion5 enhancements
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0005_remove_reservationbillet_otp_sms_code_and_more'),
        ('itineraries', '0003_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='itineraire',
            name='statut',
            field=models.CharField(
                choices=[('BROUILLON', 'Brouillon'), ('PUBLIE', 'Publié'), ('ARCHIVE', 'Archivé')],
                default='PUBLIE',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='etape',
            name='evenement',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='etapes_itineraire',
                to='events.evenement',
            ),
        ),
    ]
