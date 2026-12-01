from rest_framework import serializers
from collections.abc import Mapping
from decimal import Decimal
from django.utils import timezone
import re
from .models import MEASURE_RANGES, Consultation, Measurement, ManualNote


class ConsultationSerializer(serializers.ModelSerializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            extra = set(data) - {'occurred_at'}
            if extra: raise serializers.ValidationError({key: ['Campo desconocido.'] for key in extra})
            raw = data.get('occurred_at')
            if not isinstance(raw, str) or not re.search(r'(Z|[+-][0-9]{2}:[0-9]{2})$', raw):
                raise serializers.ValidationError({'occurred_at': ['La fecha debe incluir zona horaria.']})
        return super().to_internal_value(data)

    def validate_occurred_at(self, value):
        if timezone.is_naive(value): raise serializers.ValidationError('La fecha debe incluir zona horaria.')
        return value
    class Meta:
        model = Consultation
        fields = ['id', 'patient', 'occurred_at', 'created_at', 'updated_at']
        read_only_fields = ['id', 'patient', 'created_at', 'updated_at']


OPTIONAL_MEASURES = {
    'height_cm': 'Escribe la talla en centímetros, por ejemplo 165.5.',
    'waist_cm': 'Escribe la cintura en centímetros, por ejemplo 82.5.',
    'body_fat_pct': 'Escribe el porcentaje de grasa con números, por ejemplo 24.5.',
}


class MeasurementSerializer(serializers.ModelSerializer):
    weight_kg = serializers.DecimalField(max_digits=6, decimal_places=2, coerce_to_string=True)
    height_cm = serializers.DecimalField(max_digits=8, decimal_places=1, coerce_to_string=True,
                                         required=False, allow_null=True)
    waist_cm = serializers.DecimalField(max_digits=8, decimal_places=1, coerce_to_string=True,
                                        required=False, allow_null=True)
    body_fat_pct = serializers.DecimalField(max_digits=8, decimal_places=1, coerce_to_string=True,
                                            required=False, allow_null=True)
    bmi = serializers.SerializerMethodField()

    class Meta:
        model = Measurement
        fields = ['id', 'consultation', 'weight_kg', 'height_cm', 'waist_cm', 'body_fat_pct', 'bmi',
                  'created_at', 'updated_at']
        read_only_fields = ['id', 'consultation', 'bmi', 'created_at', 'updated_at']

    def get_bmi(self, obj):
        value = obj.bmi
        return str(value) if value is not None else None

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            extra = set(data) - {'weight_kg', *OPTIONAL_MEASURES}
            if extra: raise serializers.ValidationError({key: ['Campo desconocido.'] for key in extra})
            if not (self.partial and 'weight_kg' not in data):
                if not isinstance(data.get('weight_kg'), str):
                    raise serializers.ValidationError({'weight_kg': ['Escribe el peso con números, por ejemplo 68.5.']})
                if not re.fullmatch(r'-?[0-9]+(?:\.[0-9]{1,2})?', data['weight_kg']):
                    raise serializers.ValidationError({'weight_kg': ['Escribe el peso con números, por ejemplo 68.5.']})
            errors = {}
            for key, message in OPTIONAL_MEASURES.items():
                value = data.get(key)
                if value is None or value == '':
                    continue
                if not isinstance(value, str) or not re.fullmatch(r'-?[0-9]+(?:\.[0-9])?', value):
                    errors[key] = [message]
            if errors: raise serializers.ValidationError(errors)
            data = {key: (None if value == '' else value) for key, value in data.items()}
        return super().to_internal_value(data)

    def validate_weight_kg(self, value):
        if not Decimal('1') <= value <= Decimal('400'):
            raise serializers.ValidationError('El peso debe estar entre 1 y 400 kg.')
        return value

    def _check_range(self, field, value):
        low, high, message = MEASURE_RANGES[field]
        if value is not None and not low <= value <= high:
            raise serializers.ValidationError(message)
        return value

    def validate_height_cm(self, value): return self._check_range('height_cm', value)
    def validate_waist_cm(self, value): return self._check_range('waist_cm', value)
    def validate_body_fat_pct(self, value): return self._check_range('body_fat_pct', value)


class ManualNoteSerializer(serializers.ModelSerializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            extra = set(data) - {'kind', 'text'}
            if extra: raise serializers.ValidationError({key: ['Campo desconocido.'] for key in extra})
            if 'text' in data and not isinstance(data.get('text'), str):
                raise serializers.ValidationError({'text': ['Debe ser texto.']})
        return super().to_internal_value(data)
    class Meta:
        model = ManualNote
        fields = ['id', 'patient', 'consultation', 'kind', 'text', 'created_at', 'updated_at']
        read_only_fields = ['id', 'patient', 'consultation', 'created_at', 'updated_at']

    def validate_text(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('No puede estar vacío.')
        return value


class PatientMeasurementSerializer(MeasurementSerializer):
    """Medición con la fecha de su consulta, para listar todas las mediciones del paciente."""
    consultation_occurred_at = serializers.DateTimeField(source='consultation.occurred_at', read_only=True)

    class Meta(MeasurementSerializer.Meta):
        fields = MeasurementSerializer.Meta.fields + ['consultation_occurred_at']
