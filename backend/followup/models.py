"""Single Sprint 2 schema source. The data owner generates its migration."""
import uuid
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.conf import settings
from django.core.validators import MaxLengthValidator, RegexValidator
from django.db import models
from django.db.models.functions import Length
from django.utils import timezone
from .fields import WeightField

models.TextField.register_lookup(Length)


def validate_occurred_at(value):
    if timezone.is_naive(value):
        raise ValidationError('La fecha debe incluir zona horaria.')
    if value > timezone.now():
        raise ValidationError('La fecha no puede ser futura.')


def validate_weight(value):
    if not value.is_finite() or not Decimal('1') <= value <= Decimal('400'):
        raise ValidationError('El peso debe estar entre 1 y 400 kg.')


# Rangos de las medidas opcionales: (mínimo, máximo, mensaje para la profesional).
MEASURE_RANGES = {
    'height_cm': (Decimal('40'), Decimal('250'), 'La talla debe estar entre 40 y 250 cm.'),
    'waist_cm': (Decimal('30'), Decimal('250'), 'La cintura debe estar entre 30 y 250 cm.'),
    'body_fat_pct': (Decimal('2'), Decimal('75'), 'El porcentaje de grasa debe estar entre 2 y 75 %.'),
}


def check_range(field, value):
    low, high, message = MEASURE_RANGES[field]
    if value is not None and (not value.is_finite() or not low <= value <= high):
        raise ValidationError(message)


def validate_height(value):
    check_range('height_cm', value)


def validate_waist(value):
    check_range('waist_cm', value)


def validate_body_fat(value):
    check_range('body_fat_pct', value)


def optional_range(field):
    low, high, _ = MEASURE_RANGES[field]
    return models.Q(**{f'{field}__isnull': True}) | models.Q(**{f'{field}__gte': low, f'{field}__lte': high})


def body_mass_index(weight_kg, height_cm):
    """IMC = peso (kg) / talla (m)², redondeado a 1 decimal. None si falta un dato."""
    if weight_kg is None or height_cm is None or height_cm <= 0:
        return None
    meters = Decimal(height_cm) / Decimal('100')
    return (Decimal(weight_kg) / (meters * meters)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


class Consultation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT,
                                related_name='consultations')
    occurred_at = models.DateTimeField(validators=[validate_occurred_at])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-occurred_at', '-created_at', '-id']


class Measurement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    consultation = models.OneToOneField(Consultation, on_delete=models.PROTECT,
                                       related_name='measurement')
    weight_kg = WeightField(max_digits=6, decimal_places=2,
                                    validators=[validate_weight])
    height_cm = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True,
                                    validators=[validate_height])
    waist_cm = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True,
                                   validators=[validate_waist])
    body_fat_pct = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True,
                                       validators=[validate_body_fat])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(weight_kg__gte=Decimal('1'), weight_kg__lte=Decimal('400')),
                name='followup_weight_valid_range'),
            models.CheckConstraint(condition=optional_range('height_cm'), name='followup_height_valid_range'),
            models.CheckConstraint(condition=optional_range('waist_cm'), name='followup_waist_valid_range'),
            models.CheckConstraint(condition=optional_range('body_fat_pct'), name='followup_body_fat_valid_range'),
        ]

    @property
    def bmi(self):
        return body_mass_index(self.weight_kg, self.height_cm)


class ManualNote(models.Model):
    class Kind(models.TextChoices):
        NOTE = 'note', 'Nota'
        PREFERENCE = 'preference', 'Preferencia'
        RESTRICTION = 'restriction', 'Restricción'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Las notas son del paciente (gustos, preferencias, restricciones), no de una consulta concreta.
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='notes')
    consultation = models.ForeignKey(Consultation, on_delete=models.PROTECT,
                                     related_name='notes', null=True, blank=True)
    kind = models.CharField(max_length=11, choices=Kind.choices)
    text = models.TextField(validators=[MaxLengthValidator(2000), RegexValidator(r'\S')])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.CheckConstraint(condition=models.Q(kind__in=['note', 'preference', 'restriction']),
                                   name='followup_note_kind_valid'),
            models.CheckConstraint(condition=models.Q(text__regex=r'\S'),
                                   name='followup_note_not_blank'),
            models.CheckConstraint(condition=models.Q(text__length__lte=2000),
                                   name='followup_note_max_length'),
        ]

    def clean(self):
        super().clean()
        if isinstance(self.text, str):
            self.text = self.text.strip()
        if self.consultation_id and self.consultation.patient_id != self.patient_id:
            raise ValidationError('La consulta debe pertenecer al paciente de la nota.')
def document_upload_path(instance, filename):
    return f'private-documents/{instance.patient_id}/{uuid.uuid4()}{Path(filename).suffix.lower()}'


class Document(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='documents')
    consultation = models.ForeignKey(Consultation, on_delete=models.PROTECT, related_name='documents',
                                     null=True, blank=True)
    class Category(models.TextChoices):
        BLOOD_TEST = 'blood_test', 'Análisis de sangre'
        CLINICAL_DATA = 'clinical_data', 'Datos clínicos'
        OTHER = 'other', 'Otro'

    file = models.FileField(upload_to=document_upload_path)
    category = models.CharField(max_length=32, choices=Category.choices, default=Category.OTHER)
    title = models.CharField(max_length=120, blank=True, default='')
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=64)
    size_bytes = models.PositiveIntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if self.consultation_id and self.consultation.patient_id != self.patient_id:
            raise ValidationError('La consulta debe pertenecer al paciente del documento.')
        if self.category == self.Category.OTHER and not self.title.strip():
            raise ValidationError({'title': 'Escribe el nombre del documento.'})
        if self.content_type not in {'application/pdf', 'image/jpeg', 'image/png'}:
            raise ValidationError('Tipo de archivo no permitido.')
        if self.size_bytes > 10 * 1024 * 1024:
            raise ValidationError('El archivo supera 10 MiB.')


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='audit_events')
    patient = models.ForeignKey('patients.Patient', on_delete=models.PROTECT, related_name='audit_events',
                                null=True, blank=True)
    event = models.CharField(max_length=64)
    outcome = models.CharField(max_length=16)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
