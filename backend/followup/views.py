from decimal import Decimal
from pathlib import Path
from uuid import UUID
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Prefetch
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.http import FileResponse
from rest_framework.pagination import PageNumberPagination
from .models import MEASURE_RANGES, AuditEvent, Consultation, Document, Measurement, ManualNote

RANGE_CONSTRAINTS = {'height_cm': 'followup_height_valid_range', 'waist_cm': 'followup_waist_valid_range',
                     'body_fat_pct': 'followup_body_fat_valid_range'}
from .serializers import ConsultationSerializer, MeasurementSerializer, ManualNoteSerializer, PatientMeasurementSerializer
from patients.models import Patient


class ConsultationWithMeasurementSerializer(ConsultationSerializer):
    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['measurement'] = MeasurementSerializer(instance.measurement).data if hasattr(instance, 'measurement') else None
        return data


def patient_for(user, patient_id):
    return Patient.objects.filter(id=patient_id, owner=user).first()


def consultation_for(user, consultation_id):
    return Consultation.objects.select_related('patient').filter(id=consultation_id, patient__owner=user).first()

def paged(request, queryset, serializer):
    for key in ('page', 'page_size'):
        if key in request.query_params and (not request.query_params[key].isdigit() or int(request.query_params[key]) < 1):
            return Response({key: ['Parámetro de paginación inválido.']}, status=400)
    pager = PageNumberPagination(); pager.page_size = 20; pager.page_size_query_param = 'page_size'; pager.max_page_size = 100
    page = pager.paginate_queryset(queryset, request)
    return pager.get_paginated_response(serializer(page, many=True).data)

def audit(request, patient, event, outcome='success'):
    AuditEvent.objects.create(actor=request.user, patient=patient, event=event, outcome=outcome)

def json_only(request):
    return request.content_type.split(';')[0] == 'application/json'


DOCUMENT_SIGNATURES = {
    'application/pdf': b'%PDF-',
    'image/jpeg': b'\xff\xd8\xff',
    'image/png': b'\x89PNG\r\n\x1a\n',
}


def valid_document_signature(uploaded):
    expected = DOCUMENT_SIGNATURES.get(uploaded.content_type or '')
    if expected is None:
        return False
    position = uploaded.tell()
    try:
        return uploaded.read(len(expected)).startswith(expected)
    finally:
        uploaded.seek(position)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def consultations(request, patient_id):
    patient = patient_for(request.user, patient_id)
    if not patient: return Response(status=status.HTTP_404_NOT_FOUND)
    if request.method == 'POST' and not json_only(request): return Response(status=415)
    if request.method == 'GET':
        # Incluye la medición de cada consulta (H-17): la tabla de Consultas la muestra igual que Historial.
        return paged(request, Consultation.objects.filter(patient=patient).select_related('measurement'),
                     ConsultationWithMeasurementSerializer)
    serializer = ConsultationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        with transaction.atomic():
            item = serializer.save(patient=patient)
    except (IntegrityError, DjangoValidationError):
        return Response({'non_field_errors': ['No se pudo guardar la consulta.']}, status=400)
    audit(request, patient, 'consultation.create')
    return Response(ConsultationSerializer(item).data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def measurements(request, consultation_id):
    consultation = consultation_for(request.user, consultation_id)
    if not consultation: return Response(status=status.HTTP_404_NOT_FOUND)
    if request.method == 'POST' and not json_only(request): return Response(status=415)
    if request.method == 'GET':
        return paged(request, Measurement.objects.filter(consultation=consultation), MeasurementSerializer)
    serializer = MeasurementSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        with transaction.atomic(): measurement = serializer.save(consultation=consultation)
    except IntegrityError as exc:
        cause = getattr(exc, '__cause__', None)
        constraint = getattr(getattr(cause, 'diag', None), 'constraint_name', '') or ''
        message = str(cause or exc).lower()
        if constraint == 'followup_measurement_consultation_id_key' or 'consultation_id' in message and 'unique' in message:
            return Response({'non_field_errors': ['Esta consulta ya tiene una medición.']}, status=400)
        if constraint == 'followup_weight_valid_range' or 'followup_weight_valid_range' in message:
            return Response({'weight_kg': ['El peso debe estar entre 1 y 400 kg.']}, status=400)
        for field, name in RANGE_CONSTRAINTS.items():
            if constraint == name or name in message:
                return Response({field: [MEASURE_RANGES[field][2]]}, status=400)
        return Response({'non_field_errors': ['No se pudo guardar la medición.']}, status=400)
    except DjangoValidationError as exc:
        return Response({'weight_kg': ['Escribe el peso con números, por ejemplo 68.5.']}, status=400)
    audit(request, consultation.patient, 'measurement.create')
    return Response(MeasurementSerializer(measurement).data, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def notes(request, consultation_id):
    consultation = consultation_for(request.user, consultation_id)
    if not consultation: return Response(status=404)
    return notes_response(request, consultation.patient, consultation.notes.all(), consultation)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def patient_notes(request, patient_id):
    patient = patient_for(request.user, patient_id)
    if not patient: return Response(status=404)
    return notes_response(request, patient, ManualNote.objects.filter(patient=patient), None)


def notes_response(request, patient, queryset, consultation):
    if request.method == 'POST' and not json_only(request): return Response(status=415)
    if request.method == 'GET': return paged(request, queryset, ManualNoteSerializer)
    serializer = ManualNoteSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        with transaction.atomic():
            item = serializer.save(patient=patient, consultation=consultation)
    except (IntegrityError, DjangoValidationError):
        return Response({'non_field_errors': ['No se pudo guardar la nota.']}, status=400)
    audit(request, patient, 'note.create')
    return Response(ManualNoteSerializer(item).data, status=201)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def history(request, patient_id):
    patient = patient_for(request.user, patient_id)
    if not patient: return Response(status=404)
    rows = Consultation.objects.filter(patient=patient).select_related('measurement')
    for key in ('page', 'page_size'):
        if key in request.query_params and (not request.query_params[key].isdigit() or int(request.query_params[key]) < 1):
            return Response({key: ['Parámetro de paginación inválido.']}, status=400)
    pager = PageNumberPagination(); pager.page_size = 20; pager.page_size_query_param = 'page_size'; pager.max_page_size = 100
    page = pager.paginate_queryset(rows, request)
    values = [ConsultationSerializer(row).data | {'measurement': MeasurementSerializer(row.measurement).data if hasattr(row, 'measurement') else None} for row in page]
    return pager.get_paginated_response(values)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def consultation_detail(request, consultation_id):
    item = consultation_for(request.user, consultation_id)
    return Response(ConsultationSerializer(item).data) if item else Response(status=404)

def range_error_response(exc):
    cause = getattr(exc, '__cause__', None)
    constraint = getattr(getattr(cause, 'diag', None), 'constraint_name', '') or ''
    message = str(cause or exc).lower()
    if constraint == 'followup_weight_valid_range' or 'followup_weight_valid_range' in message:
        return Response({'weight_kg': ['El peso debe estar entre 1 y 400 kg.']}, status=400)
    for field, name in RANGE_CONSTRAINTS.items():
        if constraint == name or name in message:
            return Response({field: [MEASURE_RANGES[field][2]]}, status=400)
    return Response({'non_field_errors': ['No se pudo guardar la medición.']}, status=400)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def measurement_detail(request, measurement_id):
    item = Measurement.objects.select_related('consultation__patient').filter(id=measurement_id, consultation__patient__owner=request.user).first()
    if not item: return Response(status=404)
    if request.method == 'GET': return Response(PatientMeasurementSerializer(item).data)
    if not json_only(request): return Response(status=415)
    serializer = PatientMeasurementSerializer(item, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    try:
        with transaction.atomic(): item = serializer.save()
    except IntegrityError as exc:
        return range_error_response(exc)
    audit(request, item.consultation.patient, 'measurement.update')
    return Response(PatientMeasurementSerializer(item).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def patient_measurements(request, patient_id):
    """Todas las mediciones del paciente, de la consulta más reciente a la más antigua."""
    patient = patient_for(request.user, patient_id)
    if not patient: return Response(status=404)
    rows = (Measurement.objects.filter(consultation__patient=patient).select_related('consultation')
            .order_by('-consultation__occurred_at', '-consultation__created_at', '-id'))
    return paged(request, rows, PatientMeasurementSerializer)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def note_detail(request, note_id):
    item = ManualNote.objects.select_related('patient').filter(id=note_id, patient__owner=request.user).first()
    return Response(ManualNoteSerializer(item).data) if item else Response(status=404)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def summary(request, patient_id):
    patient = patient_for(request.user, patient_id)
    if not patient: return Response(status=404)
    rows = Consultation.objects.filter(patient=patient).select_related('measurement')
    measured = [row.measurement for row in rows if hasattr(row, 'measurement')]

    def latest(attr):
        # La medición más reciente que tenga ese dato (las medidas opcionales pueden faltar).
        value = next((getattr(item, attr) for item in measured if getattr(item, attr) is not None), None)
        return str(value) if value is not None else None
    return Response({'patient': str(patient.id), 'consultations': rows.count(), 'measurements': len(measured),
                     'latest_weight_kg': latest('weight_kg'), 'latest_height_cm': latest('height_cm'),
                     'latest_bmi': latest('bmi'), 'latest_waist_cm': latest('waist_cm'),
                     'latest_body_fat_pct': latest('body_fat_pct')})

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def documents(request, patient_id):
    patient = patient_for(request.user, patient_id)
    if not patient: return Response(status=404)
    if request.method == 'GET':
        values = [{'id': str(item.id), 'consultation': str(item.consultation_id) if item.consultation_id else None, 'category': item.category, 'category_label': item.get_category_display(), 'title': item.title, 'original_name': item.original_name, 'content_type': item.content_type, 'size_bytes': item.size_bytes, 'uploaded_at': item.uploaded_at} for item in Document.objects.filter(patient=patient).order_by('-uploaded_at')]
        return Response(values)
    category = str(request.data.get('category') or Document.Category.OTHER)
    title = str(request.data.get('title') or '').strip()
    found = {}
    if category not in Document.Category.values: found['category'] = ['Elige un tipo de documento válido.']
    if len(title) > 120: found['title'] = ['Usa como máximo 120 caracteres.']
    uploaded = request.FILES.get('file')
    if not uploaded: found['file'] = ['Completa este campo.']
    if found: return Response(found, status=400)
    if category == Document.Category.OTHER and not title:
        title = (Path(uploaded.name).stem or uploaded.name)[:120]
    if not valid_document_signature(uploaded):
        return Response({'file': ['Sube un archivo PDF, PNG o JPG.']}, status=400)
    consultation_id = request.data.get('consultation')
    if consultation_id:
        try:
            UUID(str(consultation_id))
        except (TypeError, ValueError, AttributeError):
            return Response({'consultation': ['UUID inválido.']}, status=400)
    consultation = consultation_for(request.user, consultation_id) if consultation_id else None
    if consultation_id and (not consultation or consultation.patient_id != patient.id): return Response({'consultation': ['Consulta inválida.']}, status=400)
    item = Document(patient=patient, consultation=consultation, category=category, title=title, file=uploaded, original_name=uploaded.name, content_type=uploaded.content_type or '', size_bytes=uploaded.size)
    try:
        item.full_clean()
        with transaction.atomic():
            item.save()
    except DjangoValidationError as exc:
        messages = exc.messages
        message = messages[0] if messages else 'Completa este campo.'
        if '10 MiB' in message:
            message = 'El archivo supera el límite de 10 MiB.'
        elif 'Tipo de archivo' in message:
            message = 'Sube un archivo PDF, PNG o JPG.'
        return Response({'file': [message]}, status=400)
    except IntegrityError:
        return Response({'non_field_errors': ['No se pudo guardar el documento.']}, status=400)
    audit(request, patient, 'document.upload')
    return Response({'id': str(item.id)}, status=201)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def document_download(request, document_id):
    item = Document.objects.select_related('patient').filter(id=document_id, patient__owner=request.user).first()
    if not item: return Response(status=404)
    audit(request, item.patient, 'document.download')
    return FileResponse(item.file.open('rb'), as_attachment=True, filename=item.original_name, content_type=item.content_type)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def evolution(request, consultation_id):
    current = consultation_for(request.user, consultation_id)
    if not current: return Response(status=404)
    rows = list(Consultation.objects.filter(patient=current.patient).select_related('measurement').order_by('occurred_at','created_at','id'))
    index = next(i for i, row in enumerate(rows) if row.id == current.id)
    previous = rows[index - 1] if index else None
    def weight(row):
        value = row.measurement.weight_kg if row and hasattr(row, 'measurement') else None
        return value, value is not None and (not value.is_finite() or value <= 0 or value > Decimal('9999.99'))
    now, now_invalid = weight(current)
    before, before_invalid = weight(previous)
    if now_invalid or before_invalid: state, delta = 'invalid_data', None
    elif previous is None: state, delta = 'first', None
    elif now is None or before is None: state, delta = 'insufficient_data', None
    else:
        delta = now - before; state = 'increase' if delta > 0 else 'decrease' if delta < 0 else 'equal'
    def metric(attr):
        def read(row):
            return getattr(row.measurement, attr, None) if row and hasattr(row, 'measurement') else None
        prev_value, cur_value = read(previous), read(current)
        diff = cur_value - prev_value if prev_value is not None and cur_value is not None else None
        return {'previous': str(prev_value) if prev_value is not None else None,
                'current': str(cur_value) if cur_value is not None else None,
                'delta': str(diff) if diff is not None else None}
    return Response({'consultation_id': str(current.id), 'status': state, 'previous_consultation_id': str(previous.id) if previous else None, 'previous_weight_kg': str(before) if before is not None else None, 'current_weight_kg': str(now) if now is not None else None, 'delta_kg': str(delta) if delta is not None else None,
                     'metrics': {attr: metric(attr) for attr in ('height_cm', 'bmi', 'waist_cm', 'body_fat_pct')}})
