from django.db import migrations, models
import django.db.models.deletion


def fill_patient(apps, schema_editor):
    ManualNote = apps.get_model('followup', 'ManualNote')
    for note in ManualNote.objects.select_related('consultation').filter(patient__isnull=True):
        note.patient_id = note.consultation.patient_id
        note.save(update_fields=['patient'])


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0001_initial'),
        ('followup', '0005_documento_tipo_nombre'),
    ]

    operations = [
        migrations.AddField(
            model_name='manualnote',
            name='patient',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='notes', to='patients.patient'),
        ),
        migrations.RunPython(fill_patient, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='manualnote',
            name='patient',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                    related_name='notes', to='patients.patient'),
        ),
        migrations.AlterField(
            model_name='manualnote',
            name='consultation',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='notes', to='followup.consultation'),
        ),
    ]
