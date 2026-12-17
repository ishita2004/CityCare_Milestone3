# Event catalogue

19 events on 7 topics. JSON Schemas are in `schemas/`, valid examples in `examples/`.

Rules for every event:

- **Envelope**: `event_id`, `event_type`, `occurred_at`, `source`, `correlation_id`, `traceparent`, `data`.
- **Outbox**: the event is saved in the same transaction as the change, then published by a relay. A crash cannot lose it.
- **Idempotent**: each consumer stores the event id. A second delivery changes nothing.
- **Retry**: 5 attempts, then the dead-letter queue. A malformed event goes there at once.
- **Privacy**: ids only. No names, contact details, lab values or notes. The contract tests check this.

| Event | Topic | Publisher | Data | Consumers of the topic |
|---|---|---|---|---|
| `PatientRegistered` | patient-events | patient-service | `patient_id` | emr-service, billing-service, notification-service |
| `AppointmentBooked` | appointment-events | appointment-service | `appointment_id`, `patient_id`, `doctor_id`, `slot_id`, `slot`, `department` | doctor-service, emr-service, notification-service, agent-orchestrator |
| `AppointmentRescheduled` | appointment-events | appointment-service | `appointment_id`, `patient_id`, `doctor_id`, `slot_id`, `slot`, `old_slot_id` | doctor-service, emr-service, notification-service, agent-orchestrator |
| `AppointmentCancelled` | appointment-events | appointment-service | `appointment_id`, `patient_id`, `doctor_id`, `slot_id`, `slot` | doctor-service, emr-service, notification-service, agent-orchestrator |
| `WaitingListOffered` | appointment-events | appointment-service | `waiting_id`, `patient_id`, `slot_id`, `slot`, `department` | doctor-service, emr-service, notification-service, agent-orchestrator |
| `PatientCheckedIn` | appointment-events | appointment-service | `appointment_id`, `patient_id`, `doctor_id`, `department`, `time` | doctor-service, emr-service, notification-service, agent-orchestrator |
| `LabOrdered` | emr-events | emr-service | `order_id`, `patient_id`, `doctor_id`, `encounter_id`, `tests` | lab-service, pharmacy-service, billing-service, agent-orchestrator |
| `PrescriptionIssued` | emr-events | emr-service | `prescription_id`, `patient_id`, `doctor_id`, `encounter_id`, `items` | lab-service, pharmacy-service, billing-service, agent-orchestrator |
| `EncounterClosed` | emr-events | emr-service | `encounter_id`, `patient_id`, `doctor_id`, `encounter_type`, `services` | lab-service, pharmacy-service, billing-service, agent-orchestrator |
| `LabResultReady` | lab-events | lab-service | `order_id`, `patient_id`, `doctor_id`, `encounter_id`, `result_ref`, `abnormal`, `tests` | emr-service, billing-service, notification-service, agent-orchestrator |
| `CriticalLabValueDetected` | lab-events | lab-service | `alert_id`, `order_id`, `patient_id`, `doctor_id`, `test` | emr-service, billing-service, notification-service, agent-orchestrator |
| `MedicationDispensed` | pharmacy-events | pharmacy-service | `prescription_id`, `patient_id`, `encounter_id`, `items` | emr-service, billing-service, notification-service, agent-orchestrator |
| `StockBelowReorderLevel` | pharmacy-events | pharmacy-service | `drug_id`, `category`, `level`, `reorder_level` | emr-service, billing-service, notification-service, agent-orchestrator |
| `InvoiceGenerated` | billing-events | billing-service | `invoice_id`, `patient_id`, `amount`, `type` | notification-service |
| `PaymentReceived` | billing-events | billing-service | `invoice_id`, `patient_id`, `amount` | notification-service |
| `PatientAdmitted` | bed-events | bed-service | `admission_id`, `patient_id`, `doctor_id`, `bed_id`, `ward` | emr-service, billing-service, notification-service, agent-orchestrator |
| `PatientTransferred` | bed-events | bed-service | `admission_id`, `patient_id`, `bed_id`, `ward` | emr-service, billing-service, notification-service, agent-orchestrator |
| `PatientDischarged` | bed-events | bed-service | `admission_id`, `patient_id`, `bed_id`, `ward`, `days` | emr-service, billing-service, notification-service, agent-orchestrator |
| `AdmissionCancelled` | bed-events | bed-service | `admission_id`, `patient_id`, `bed_id` | emr-service, billing-service, notification-service, agent-orchestrator |
