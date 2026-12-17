"""Event catalogue (section 4.2): the single source of truth for topics, producers and key fields.

events/schemas/*.json is generated from this file by scripts/export_contracts.py; contract tests validate both sides.
"""

P, A, E, L, R, B, W = ("patient-events", "appointment-events", "emr-events", "lab-events", "pharmacy-events",
                       "billing-events", "bed-events")

# event_type -> (topic, producer, required data fields)
CATALOGUE: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "PatientRegistered": (P, "patient-service", ("patient_id",)),
    "AppointmentBooked": (A, "appointment-service",
                          ("appointment_id", "patient_id", "doctor_id", "slot_id", "slot", "department")),
    "AppointmentRescheduled": (A, "appointment-service",
                               ("appointment_id", "patient_id", "doctor_id", "slot_id", "slot", "old_slot_id")),
    "AppointmentCancelled": (A, "appointment-service",
                             ("appointment_id", "patient_id", "doctor_id", "slot_id", "slot")),
    "WaitingListOffered": (A, "appointment-service", ("waiting_id", "patient_id", "slot_id", "slot", "department")),
    "PatientCheckedIn": (A, "appointment-service",
                         ("appointment_id", "patient_id", "doctor_id", "department", "time")),
    "LabOrdered": (E, "emr-service", ("order_id", "patient_id", "doctor_id", "encounter_id", "tests")),
    "PrescriptionIssued": (E, "emr-service", ("prescription_id", "patient_id", "doctor_id", "encounter_id", "items")),
    "EncounterClosed": (E, "emr-service", ("encounter_id", "patient_id", "doctor_id", "encounter_type", "services")),
    "LabResultReady": (L, "lab-service",
                       ("order_id", "patient_id", "doctor_id", "encounter_id", "result_ref", "abnormal", "tests")),
    "CriticalLabValueDetected": (L, "lab-service", ("alert_id", "order_id", "patient_id", "doctor_id", "test")),
    "MedicationDispensed": (R, "pharmacy-service", ("prescription_id", "patient_id", "encounter_id", "items")),
    "StockBelowReorderLevel": (R, "pharmacy-service", ("drug_id", "category", "level", "reorder_level")),
    "InvoiceGenerated": (B, "billing-service", ("invoice_id", "patient_id", "amount", "type")),
    "PaymentReceived": (B, "billing-service", ("invoice_id", "patient_id", "amount")),
    "PatientAdmitted": (W, "bed-service", ("admission_id", "patient_id", "doctor_id", "bed_id", "ward")),
    "PatientTransferred": (W, "bed-service", ("admission_id", "patient_id", "bed_id", "ward")),
    "PatientDischarged": (W, "bed-service", ("admission_id", "patient_id", "bed_id", "ward", "days")),
    "AdmissionCancelled": (W, "bed-service", ("admission_id", "patient_id", "bed_id")),
}

# Free text and identity must never travel in an event.
FORBIDDEN_FIELDS = {"name", "phone", "email", "address", "dob", "notes", "note", "diagnosis", "complaints", "insurance_id"}
