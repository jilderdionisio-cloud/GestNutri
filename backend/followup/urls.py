from django.urls import path
from . import views

urlpatterns = [
    path('patients/<uuid:patient_id>/consultations/', views.consultations),
    path('patients/<uuid:patient_id>/history/', views.history),
    path('patients/<uuid:patient_id>/measurements/', views.patient_measurements),
    path('patients/<uuid:patient_id>/notes/', views.patient_notes),
    path('consultations/<uuid:consultation_id>/measurements/', views.measurements),
    path('consultations/<uuid:consultation_id>/notes/', views.notes),
    path('consultations/<uuid:consultation_id>/evolution/', views.evolution),
    path('consultations/<uuid:consultation_id>/', views.consultation_detail),
    path('measurements/<uuid:measurement_id>/', views.measurement_detail),
    path('notes/<uuid:note_id>/', views.note_detail),
    path('patients/<uuid:patient_id>/summary/', views.summary),
    path('patients/<uuid:patient_id>/documents/', views.documents),
    path('documents/<uuid:document_id>/download/', views.document_download),
]
