---
title: Tariff and claim rules
audience: staff
source: synthetic, written for Milestone 3
---

## Outpatient claims
An outpatient claim needs the invoice, the prescription and the insurance card. Rule DOC-01 reports every missing document.

## Inpatient claims
An inpatient claim needs the invoice, the discharge summary, lab reports, the prescription, the insurance card and the pre-authorisation. Rule DOC-01 reports every missing document. Rule CHG-01 warns when there is no bed charge.

## Diagnosis codes
At least one diagnosis code in ICD-10 format (a letter and two digits, for example J06 or E11.9) is required. COD-01: no code. COD-02: wrong format. Codes are entered by the billing officer from the doctor's record.

## High amounts
Claims above 100000 INR need approval by a senior billing officer before submission (rule AMT-01).

## Bed day rule
Every started day of a stay is charged as one bed day. The minimum is one day.
