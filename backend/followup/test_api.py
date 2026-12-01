from datetime import timedelta
from decimal import Decimal
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.test import APIRequestFactory, force_authenticate
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError

from patients.models import Patient
from .models import AuditEvent, ManualNote
from .views import evolution


class FollowupApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username='owner')
        cls.other = get_user_model().objects.create_user(username='other')
        cls.patient = Patient.objects.create(owner=cls.owner, first_name='Ana', last_name='Prueba', phone='+12025550123')
        cls.other_patient = Patient.objects.create(owner=cls.other, first_name='Otra', last_name='Prueba', phone='+12025550124')

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def consultation(self, patient=None, days=1):
        response = self.client.post(f'/api/v1/patients/{patient or self.patient.id}/consultations/',
                                    {'occurred_at': (timezone.now() - timedelta(days=days)).isoformat()}, format='json')
        self.assertEqual(response.status_code, 201)
        return response.json()

    def test_owner_can_create_history_measurement_notes_and_evolution(self):
        first = self.consultation(days=2)
        second = self.consultation(days=1)
        self.assertEqual(self.client.post(f"/api/v1/consultations/{first['id']}/measurements/", {'weight_kg': '70.00'}, format='json').status_code, 201)
        self.assertEqual(self.client.post(f"/api/v1/consultations/{second['id']}/measurements/", {'weight_kg': '71.25'}, format='json').status_code, 201)
        self.assertEqual(self.client.post(f"/api/v1/consultations/{second['id']}/notes/", {'kind': 'note', 'text': 'Dato ficticio'}, format='json').status_code, 201)
        history = self.client.get(f'/api/v1/patients/{self.patient.id}/history/').json()
        self.assertEqual(len(history['results']), 2)
        evolution = self.client.get(f"/api/v1/consultations/{second['id']}/evolution/").json()
        self.assertEqual(evolution['status'], 'increase')
        self.assertEqual(evolution['delta_kg'], '1.25')

    def test_isolation_and_measurement_cardinality(self):
        mine = self.consultation()
        self.assertEqual(self.client.post(f"/api/v1/consultations/{mine['id']}/measurements/", {'weight_kg': '70.00'}, format='json').status_code, 201)
        self.assertEqual(self.client.post(f"/api/v1/consultations/{mine['id']}/measurements/", {'weight_kg': '71.00'}, format='json').status_code, 400)
        self.assertEqual(self.client.get(f'/api/v1/patients/{self.other_patient.id}/history/').status_code, 404)
        self.assertEqual(self.client.post(f'/api/v1/patients/{self.other_patient.id}/consultations/', {'occurred_at': (timezone.now() - timedelta(days=1)).isoformat()}, format='json').status_code, 404)

    def test_second_account_cannot_read_or_write_first_accounts_records(self):
        consultation = self.consultation()
        measurement_url = f"/api/v1/consultations/{consultation['id']}/measurements/"
        measurement = self.client.post(
            measurement_url, {'weight_kg': '68.5'}, format='json').json()
        note_url = f"/api/v1/consultations/{consultation['id']}/notes/"
        note = self.client.post(note_url, {
            'kind': 'note', 'text': 'Nota ficticia de aislamiento'}, format='json').json()

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            document_url = f'/api/v1/patients/{self.patient.id}/documents/'
            uploaded = SimpleUploadedFile(
                'ficticio.png', b'\x89PNG\r\n\x1a\ncontenido ficticio', content_type='image/png')
            response = self.client.post(document_url, {'file': uploaded}, format='multipart')
            self.assertEqual(response.status_code, 201)
            document_id = response.json()['id']
            document = self.client.get(document_url).json()[0]
            self.assertEqual(document['content_type'], 'image/png')
            self.assertIs(type(document['size_bytes']), int)
            self.assertGreater(document['size_bytes'], 0)

            self.client.force_authenticate(self.other)
            patient_url = f'/api/v1/patients/{self.patient.id}/'
            self.assertEqual(self.client.get('/api/v1/patients/').json()['count'], 1)
            self.assertEqual(self.client.get('/api/v1/patients/?search=Ana').json()['count'], 0)
            self.assertEqual(self.client.get(patient_url).status_code, 404)
            self.assertEqual(self.client.patch(patient_url, {'first_name': 'Ajena'},
                                               format='json').status_code, 404)
            self.assertEqual(self.client.get(
                f'/api/v1/patients/{self.patient.id}/consultations/').status_code, 404)
            self.assertEqual(self.client.post(
                f'/api/v1/patients/{self.patient.id}/consultations/',
                {'occurred_at': (timezone.now() - timedelta(days=1)).isoformat()},
                format='json').status_code, 404)
            self.assertEqual(self.client.get(
                f'/api/v1/patients/{self.patient.id}/history/').status_code, 404)
            self.assertEqual(self.client.get(
                f'/api/v1/patients/{self.patient.id}/summary/').status_code, 404)
            self.assertEqual(self.client.get(document_url).status_code, 404)
            self.assertEqual(self.client.post(document_url, {
                'file': SimpleUploadedFile('otro.png', b'\x89PNG\r\n\x1a\n',
                                           content_type='image/png')},
                format='multipart').status_code, 404)
            self.assertEqual(self.client.get(measurement_url).status_code, 404)
            self.assertEqual(self.client.post(measurement_url, {'weight_kg': '70'},
                                              format='json').status_code, 404)
            self.assertEqual(self.client.get(
                f"/api/v1/consultations/{consultation['id']}/").status_code, 404)
            self.assertEqual(self.client.get(
                f"/api/v1/measurements/{measurement['id']}/").status_code, 404)
            self.assertEqual(self.client.get(note_url).status_code, 404)
            self.assertEqual(self.client.post(note_url, {
                'kind': 'note', 'text': 'Intento de acceso'}, format='json').status_code, 404)
            self.assertEqual(self.client.get(
                f"/api/v1/notes/{note['id']}/").status_code, 404)
            self.assertEqual(self.client.get(
                f'/api/v1/documents/{document_id}/download/').status_code, 404)

    def test_strict_input_pagination_and_details(self):
        endpoint = f'/api/v1/patients/{self.patient.id}/consultations/'
        self.assertEqual(self.client.post(endpoint, {'occurred_at': '2026-01-01T10:00:00'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(endpoint, {'occurred_at': (timezone.now()-timedelta(days=1)).isoformat(), 'unexpected': True}, format='json').status_code, 400)
        item = self.consultation()
        measure = self.client.post(f"/api/v1/consultations/{item['id']}/measurements/", {'weight_kg': '70.00'}, format='json').json()
        self.assertEqual(self.client.post(f"/api/v1/consultations/{item['id']}/measurements/", {'weight_kg': 70}, format='json').status_code, 400)
        self.assertEqual(self.client.get(endpoint + '?page=1&page_size=1').json()['count'], 1)
        self.assertEqual(self.client.get(f"/api/v1/consultations/{item['id']}/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/measurements/{measure['id']}/").status_code, 200)
        note = self.client.post(f"/api/v1/consultations/{item['id']}/notes/", {'kind': 'note', 'text': 'X'}, format='json').json()
        self.assertEqual(self.client.get(f"/api/v1/notes/{note['id']}/").status_code, 200)
        self.assertEqual(self.client.get(endpoint + '?page=bad').status_code, 400)
        self.assertEqual(self.client.get(endpoint + '?page_size=0').status_code, 400)
        history = f'/api/v1/patients/{self.patient.id}/history/'
        self.assertEqual(self.client.get(history + '?page=bad').status_code, 400)
        self.assertEqual(self.client.get(history + '?page_size=-1').status_code, 400)
        self.assertEqual(self.client.post(endpoint, {'occurred_at': '2026-01-01T00:00:00Z'}, format='multipart').status_code, 415)
        self.assertEqual(self.client.post(f"/api/v1/consultations/{item['id']}/measurements/", {'weight_kg': '7e1'}, format='json').status_code, 400)

    def test_invalid_writes_return_field_error_objects(self):
        consultations = f'/api/v1/patients/{self.patient.id}/consultations/'
        invalid_consultation = self.client.post(consultations, {'occurred_at': 'sin-fecha'}, format='json')
        self.assertEqual(invalid_consultation.status_code, 400)
        self.assertIn('occurred_at', invalid_consultation.json())

        consultation = self.consultation()
        measurement_url = f"/api/v1/consultations/{consultation['id']}/measurements/"
        invalid_weight = self.client.post(measurement_url, {'weight_kg': 'abc'}, format='json')
        self.assertEqual(invalid_weight.status_code, 400)
        self.assertEqual(invalid_weight.json(), {
            'weight_kg': ['Escribe el peso con números, por ejemplo 68.5.']})
        self.assertEqual(self.client.post(measurement_url, {'weight_kg': '70'}, format='json').status_code, 201)
        duplicate = self.client.post(measurement_url, {'weight_kg': '71'}, format='json')
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(duplicate.json(), {
            'non_field_errors': ['Esta consulta ya tiene una medición.']})

        notes_url = f"/api/v1/consultations/{consultation['id']}/notes/"
        invalid_note = self.client.post(notes_url, {'kind': 'desconocido', 'text': 'x'}, format='json')
        self.assertEqual(invalid_note.status_code, 400)
        self.assertIn('kind', invalid_note.json())

        documents_url = f'/api/v1/patients/{self.patient.id}/documents/'
        invalid_document = self.client.post(documents_url, {
            'file': SimpleUploadedFile('nota.txt', b'texto', content_type='text/plain')})
        self.assertEqual(invalid_document.status_code, 400)
        self.assertEqual(invalid_document.json(), {
            'file': ['Sube un archivo PDF, PNG o JPG.']})

    def test_weight_range_rejects_invalid_values_and_accepts_boundaries(self):
        for value in ('1000', '0', '-5', '400.01'):
            consultation = self.consultation()
            response = self.client.post(
                f"/api/v1/consultations/{consultation['id']}/measurements/",
                {'weight_kg': value}, format='json')
            with self.subTest(value=value):
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {
                    'weight_kg': ['El peso debe estar entre 1 y 400 kg.']})

        for value in ('68.5', '1', '400'):
            consultation = self.consultation()
            response = self.client.post(
                f"/api/v1/consultations/{consultation['id']}/measurements/",
                {'weight_kg': value}, format='json')
            with self.subTest(value=value):
                self.assertEqual(response.status_code, 201)

    def test_weight_constraint_integrity_error_is_not_reported_as_duplicate(self):
        consultation = self.consultation()
        with patch('followup.views.MeasurementSerializer.save',
                   side_effect=IntegrityError('CHECK constraint failed: followup_weight_valid_range')):
            response = self.client.post(
                f"/api/v1/consultations/{consultation['id']}/measurements/",
                {'weight_kg': '70'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {
            'weight_kg': ['El peso debe estar entre 1 y 400 kg.']})

    def test_missing_weight_is_not_skipped(self):
        first = self.consultation(days=3)
        middle = self.consultation(days=2)
        last = self.consultation(days=1)
        self.client.post(f"/api/v1/consultations/{first['id']}/measurements/", {'weight_kg': '70.00'}, format='json')
        self.client.post(f"/api/v1/consultations/{last['id']}/measurements/", {'weight_kg': '71.00'}, format='json')
        self.assertEqual(self.client.get(f"/api/v1/consultations/{middle['id']}/evolution/").json()['status'], 'insufficient_data')
        self.assertEqual(self.client.get(f"/api/v1/consultations/{last['id']}/evolution/").json()['status'], 'insufficient_data')

    def test_note_text_requires_a_string_without_writes_or_audit(self):
        consultation = self.consultation()
        endpoint = f"/api/v1/consultations/{consultation['id']}/notes/"
        for invalid_text in (123, True, [], None):
            response = self.client.post(endpoint, {'kind': 'note', 'text': invalid_text}, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertIn('text', response.json())
        self.assertFalse(ManualNote.objects.filter(consultation_id=consultation['id']).exists())
        self.assertFalse(AuditEvent.objects.filter(patient=self.patient, event='note.create').exists())

    def test_notes_support_all_kinds_reject_2001_characters_and_keep_history_order(self):
        consultation = self.consultation()
        endpoint = f"/api/v1/consultations/{consultation['id']}/notes/"
        created = []
        for kind, text in (('note', 'Primera nota'), ('preference', 'Sin azúcar'), ('restriction', 'Sin frutos secos')):
            response = self.client.post(endpoint, {'kind': kind, 'text': text}, format='json')
            self.assertEqual(response.status_code, 201)
            created.append(response.json())
        self.assertEqual(self.client.post(endpoint, {'kind': 'note', 'text': 'x' * 2001}, format='json').status_code, 400)
        listed = self.client.get(endpoint).json()['results']
        expected_ids = [str(note_id) for note_id in ManualNote.objects.filter(consultation_id=consultation['id']).order_by('created_at', 'id').values_list('id', flat=True)]
        self.assertEqual([item['id'] for item in listed], expected_ids)
        self.assertEqual({item['kind'] for item in listed}, {'note', 'preference', 'restriction'})

    def test_notes_belong_to_the_patient_without_a_consultation(self):
        endpoint = f'/api/v1/patients/{self.patient.id}/notes/'
        response = self.client.post(endpoint, {'kind': 'preference', 'text': 'Le gusta el pescado'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()['consultation'])
        self.assertEqual(response.json()['patient'], str(self.patient.id))
        consultation = self.consultation()
        self.client.post(f"/api/v1/consultations/{consultation['id']}/notes/", {'kind': 'note', 'text': 'Antigua'}, format='json')
        listed = self.client.get(endpoint).json()['results']
        self.assertEqual([item['text'] for item in listed], ['Le gusta el pescado', 'Antigua'])
        self.assertTrue(AuditEvent.objects.filter(patient=self.patient, event='note.create').exists())
        other = f'/api/v1/patients/{self.other_patient.id}/notes/'
        self.assertEqual(self.client.get(other).status_code, 404)
        self.assertEqual(self.client.post(other, {'kind': 'note', 'text': 'X'}, format='json').status_code, 404)

    def test_invalid_data_is_defensive_for_corrupt_persisted_weight(self):
        current = SimpleNamespace(id=self.patient.id, patient=self.patient,
                                  measurement=SimpleNamespace(weight_kg=Decimal('NaN')))
        query = SimpleNamespace(select_related=lambda *args: SimpleNamespace(order_by=lambda *args: [current]))
        request = APIRequestFactory().get(f'/api/v1/consultations/{current.id}/evolution/')
        force_authenticate(request, user=self.owner)
        with patch('followup.views.consultation_for', return_value=current), \
             patch('followup.views.Consultation.objects.filter', return_value=query):
            response = evolution(request, current.id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'invalid_data')
        self.assertIsNone(response.data['delta_kg'])


class AnthropometricMeasurementTests(TestCase):
    """Talla, IMC calculado, cintura y porcentaje de grasa (todos opcionales salvo el peso)."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username='medidas')
        cls.patient = Patient.objects.create(owner=cls.owner, first_name='Paciente', last_name='Ficticio', phone='+12025550125')

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def consultation(self, days=1):
        response = self.client.post(f'/api/v1/patients/{self.patient.id}/consultations/',
                                    {'occurred_at': (timezone.now() - timedelta(days=days)).isoformat()}, format='json')
        self.assertEqual(response.status_code, 201)
        return response.json()['id']

    def measure(self, consultation_id, **values):
        return self.client.post(f'/api/v1/consultations/{consultation_id}/measurements/', values, format='json')

    def test_all_measures_are_saved_and_bmi_is_calculated(self):
        response = self.measure(self.consultation(), weight_kg='70.00', height_cm='175.0', waist_cm='82.5', body_fat_pct='21.4')
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual((data['height_cm'], data['waist_cm'], data['body_fat_pct']), ('175.0', '82.5', '21.4'))
        self.assertEqual(data['bmi'], '22.9')  # 70 / 1.75² = 22.857…

    def test_only_weight_is_still_valid_and_bmi_is_null(self):
        response = self.measure(self.consultation(), weight_kg='68.50')
        self.assertEqual(response.status_code, 201)
        self.assertEqual((response.json()['height_cm'], response.json()['bmi']), (None, None))

    def test_empty_strings_count_as_not_measured(self):
        response = self.measure(self.consultation(), weight_kg='68.50', height_cm='', waist_cm='', body_fat_pct='')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertIsNone(response.json()['waist_cm'])

    def test_out_of_range_values_are_rejected_with_clear_messages(self):
        consultation = self.consultation()
        cases = {
            'height_cm': ('300', 'La talla debe estar entre 40 y 250 cm.'),
            'waist_cm': ('10', 'La cintura debe estar entre 30 y 250 cm.'),
            'body_fat_pct': ('90', 'El porcentaje de grasa debe estar entre 2 y 75 %.'),
        }
        for field, (value, message) in cases.items():
            with self.subTest(field=field):
                response = self.measure(consultation, weight_kg='70.00', **{field: value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()[field], [message])

    def test_non_numeric_values_are_rejected(self):
        response = self.measure(self.consultation(), weight_kg='70.00', height_cm='1,75 m', waist_cm=80)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {'height_cm', 'waist_cm'})

    def test_database_rejects_out_of_range_values(self):
        from .models import Consultation, Measurement
        consultation = Consultation.objects.get(id=self.consultation())
        with self.assertRaises(IntegrityError):
            Measurement.objects.create(consultation=consultation, weight_kg=Decimal('70'), body_fat_pct=Decimal('80'))

    def test_summary_and_evolution_include_new_measures(self):
        first, second = self.consultation(days=3), self.consultation(days=1)
        self.measure(first, weight_kg='72.00', height_cm='170.0', waist_cm='90.0', body_fat_pct='28.0')
        self.measure(second, weight_kg='70.00', waist_cm='87.5')
        summary = self.client.get(f'/api/v1/patients/{self.patient.id}/summary/').json()
        self.assertEqual(summary['latest_weight_kg'], '70.00')
        self.assertEqual(summary['latest_waist_cm'], '87.5')
        # La talla y la grasa se toman de la última medición que las tenga.
        self.assertEqual((summary['latest_height_cm'], summary['latest_body_fat_pct'], summary['latest_bmi']), ('170.0', '28.0', '24.9'))
        metrics = self.client.get(f'/api/v1/consultations/{second}/evolution/').json()['metrics']
        self.assertEqual(metrics['waist_cm'], {'previous': '90.0', 'current': '87.5', 'delta': '-2.5'})
        self.assertEqual(metrics['bmi'], {'previous': '24.9', 'current': None, 'delta': None})


class ConsultationListIncludesMeasurementTests(TestCase):
    """H-17: la lista de consultas debe traer la medición para no mostrar «Sin medición» por error."""

    def test_consultations_list_includes_measurement_or_null(self):
        owner = get_user_model().objects.create_user(username='h17')
        patient = Patient.objects.create(owner=owner, first_name='H17', last_name='Ficticio', phone='+12025550126')
        client = APIClient(); client.force_authenticate(owner)
        ids = [client.post(f'/api/v1/patients/{patient.id}/consultations/', {'occurred_at': (timezone.now() - timedelta(days=days)).isoformat()}, format='json').json()['id'] for days in (2, 1)]
        client.post(f'/api/v1/consultations/{ids[0]}/measurements/', {'weight_kg': '68.50', 'height_cm': '165.0'}, format='json')
        rows = {row['id']: row for row in client.get(f'/api/v1/patients/{patient.id}/consultations/').json()['results']}
        self.assertEqual(rows[ids[0]]['measurement']['weight_kg'], '68.50')
        self.assertEqual(rows[ids[0]]['measurement']['bmi'], '25.2')
        self.assertIsNone(rows[ids[1]]['measurement'])


class MeasurementListAndEditTests(TestCase):
    """Lista de todas las mediciones con la fecha de su consulta y edición de una medición."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username='lista')
        cls.other = get_user_model().objects.create_user(username='lista-otra')
        cls.patient = Patient.objects.create(owner=cls.owner, first_name='Lista', last_name='Ficticia', phone='+12025550128')

    def setUp(self):
        self.client = APIClient(); self.client.force_authenticate(self.owner)

    def consultation(self, days):
        return self.client.post(f'/api/v1/patients/{self.patient.id}/consultations/', {'occurred_at': (timezone.now() - timedelta(days=days)).isoformat()}, format='json').json()

    def measure(self, consultation, **values):
        return self.client.post(f"/api/v1/consultations/{consultation['id']}/measurements/", values, format='json').json()

    def test_list_returns_every_measurement_with_its_consultation_date(self):
        old, new, empty = self.consultation(10), self.consultation(2), self.consultation(1)
        self.measure(old, weight_kg='72.00'); self.measure(new, weight_kg='70.00', height_cm='170.0')
        rows = self.client.get(f'/api/v1/patients/{self.patient.id}/measurements/').json()['results']
        self.assertEqual([row['consultation'] for row in rows], [new['id'], old['id']])
        self.assertEqual(rows[0]['consultation_occurred_at'][:16], new['occurred_at'][:16])
        self.assertEqual(rows[0]['bmi'], '24.2')

    def test_owner_can_edit_and_clear_optional_measures(self):
        measurement = self.measure(self.consultation(3), weight_kg='70.00', height_cm='170.0', waist_cm='90.0')
        url = f"/api/v1/measurements/{measurement['id']}/"
        response = self.client.patch(url, {'weight_kg': '69.50', 'waist_cm': None, 'body_fat_pct': '25.0'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual((data['weight_kg'], data['height_cm'], data['waist_cm'], data['body_fat_pct'], data['bmi']), ('69.50', '170.0', None, '25.0', '24.0'))
        self.assertTrue(AuditEvent.objects.filter(event='measurement.update').exists())

    def test_edit_validates_ranges_and_unknown_fields(self):
        measurement = self.measure(self.consultation(3), weight_kg='70.00')
        url = f"/api/v1/measurements/{measurement['id']}/"
        self.assertEqual(self.client.patch(url, {'weight_kg': '1000'}, format='json').json(), {'weight_kg': ['El peso debe estar entre 1 y 400 kg.']})
        self.assertEqual(self.client.patch(url, {'height_cm': '20'}, format='json').json(), {'height_cm': ['La talla debe estar entre 40 y 250 cm.']})
        self.assertEqual(self.client.patch(url, {'consultation': 'x'}, format='json').status_code, 400)

    def test_other_account_cannot_list_or_edit(self):
        measurement = self.measure(self.consultation(3), weight_kg='70.00')
        other = APIClient(); other.force_authenticate(self.other)
        self.assertEqual(other.get(f'/api/v1/patients/{self.patient.id}/measurements/').status_code, 404)
        self.assertEqual(other.patch(f"/api/v1/measurements/{measurement['id']}/", {'weight_kg': '60.00'}, format='json').status_code, 404)


class DocumentCategoryTests(TestCase):
    """Documentos del paciente con tipo (análisis de sangre, datos clínicos u otro con nombre propio)."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username='docs')
        cls.patient = Patient.objects.create(owner=cls.owner, first_name='Docs', last_name='Ficticia', phone='+12025550129')

    def setUp(self):
        self.client = APIClient(); self.client.force_authenticate(self.owner)
        self.url = f'/api/v1/patients/{self.patient.id}/documents/'

    def upload(self, name='ficticio.pdf', **data):
        return self.client.post(self.url, {'file': SimpleUploadedFile(name, b'%PDF-1.4 ficticio', content_type='application/pdf'), **data}, format='multipart')

    def test_category_and_custom_title_are_saved_and_listed_newest_first(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.assertEqual(self.upload(category='blood_test').status_code, 201)
            self.assertEqual(self.upload(category='other', title='Perfil tiroideo').status_code, 201)
            rows = self.client.get(self.url).json()
        self.assertEqual([(row['category'], row['title']) for row in rows], [('other', 'Perfil tiroideo'), ('blood_test', '')])
        self.assertEqual(rows[1]['category_label'], 'Análisis de sangre')

    def test_invalid_category_is_rejected_and_missing_title_falls_back_to_file_name(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.assertEqual(self.upload(category='desconocido').json(), {'category': ['Elige un tipo de documento válido.']})
            self.assertEqual(self.upload(name='ecografia.pdf').status_code, 201)
            row = self.client.get(self.url).json()[0]
        self.assertEqual((row['category'], row['title']), ('other', 'ecografia'))
