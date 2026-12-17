"""Writes the knowledge base (data/knowledge/*.md) and the structured drug rules (data/knowledge/drug_rules.json).

All text is original and synthetic, written for this exercise. It is not clinical guidance.
    python data/knowledge/build.py
"""
import json
import pathlib

HERE = pathlib.Path(__file__).parent

# class A, class B, severity, effect
INTERACTIONS = [
    ("anticoagulant", "nsaid", "severe", "higher risk of serious bleeding"),
    ("anticoagulant", "antiplatelet", "severe", "higher risk of serious bleeding"),
    ("anticoagulant", "sulfonamide", "severe", "stronger anticoagulant effect and bleeding risk"),
    ("anticoagulant", "nitroimidazole", "severe", "stronger anticoagulant effect and bleeding risk"),
    ("anticoagulant", "macrolide", "moderate", "stronger anticoagulant effect; closer INR monitoring"),
    ("anticoagulant", "fluoroquinolone", "moderate", "stronger anticoagulant effect; closer INR monitoring"),
    ("macrolide", "statin", "severe", "higher statin level and risk of muscle damage"),
    ("ace_inhibitor", "potassium_sparing_diuretic", "severe", "risk of high potassium"),
    ("arb", "potassium_sparing_diuretic", "severe", "risk of high potassium"),
    ("ace_inhibitor", "arb", "moderate", "risk of high potassium and kidney injury"),
    ("ace_inhibitor", "nsaid", "moderate", "reduced kidney function and weaker blood pressure control"),
    ("loop_diuretic", "nsaid", "moderate", "weaker diuretic effect and kidney strain"),
    ("ssri", "opioid", "severe", "risk of serotonin syndrome and seizures"),
    ("ssri", "nsaid", "moderate", "higher risk of stomach bleeding"),
    ("corticosteroid", "nsaid", "moderate", "higher risk of stomach ulcer"),
    ("sulfonylurea", "sulfonamide", "moderate", "risk of low blood sugar"),
    ("sulfonylurea", "fluoroquinolone", "moderate", "unstable blood sugar"),
    ("beta_blocker", "bronchodilator", "moderate", "the two medicines oppose each other"),
    ("macrolide", "antiemetic", "moderate", "heart rhythm (QT) risk"),
    ("fluoroquinolone", "antiemetic", "moderate", "heart rhythm (QT) risk"),
    ("nsaid", "nsaid", "moderate", "duplicate therapy: two anti-inflammatory medicines"),
]
ALLERGY_CLASSES = {"penicillin": ["penicillin"], "sulfonamide": ["sulfonamide"], "nsaid": ["nsaid", "antiplatelet"],
                   "macrolide": ["macrolide"]}
NICE = lambda c: c.replace("_", " ")

DOCS = {
    "hospital-faq": ("Hospital FAQ", "public", {
        "Opening hours": "Outpatient clinics are open Monday to Saturday from 9:00 to 13:00 and from 14:00 to 17:00. The Emergency Department in Block D is open 24 hours every day. The pharmacy in Block A is open from 8:00 to 22:00.",
        "Booking an appointment": "Appointments can be booked online, through the Concierge assistant, by phone or at the reception desk. Please arrive 15 minutes early and bring a photo id, previous reports and the insurance card.",
        "Rescheduling and cancelling": "An appointment can be moved or cancelled free of charge at any time before the visit. Please cancel if you cannot come so that a waiting patient can have the slot.",
        "Parking and transport": "Car parking is in the basement of Block B. The first 30 minutes are free, then 20 INR per hour. Wheelchairs are available at every entrance. Bus routes 14 and 27 stop at the main gate.",
        "Medical records and reports": "Lab reports appear online after a doctor has released them. A copy of the medical record can be requested at the records desk in Block A with a photo id. It takes three working days.",
        "Cafeteria and facilities": "The cafeteria on the ground floor of Block C is open from 7:00 to 21:00. Free Wi-Fi is available in all waiting areas. A prayer room is on the first floor of Block C.",
        "Contact and emergencies": "For an emergency call 108 for an ambulance or come to the Emergency Department in Block D. The reception desk answers general questions from 8:00 to 20:00.",
    }),
    "visiting-policy": ("Visiting policy", "public", {
        "Visiting hours": "General, surgical and private wards: 11:00 to 12:30 and 17:00 to 19:00 every day. Two visitors per patient at a time.",
        "Intensive care visits": "Intensive care: 12:00 to 12:30 and 18:00 to 18:30. One visitor at a time, gown and hand hygiene required. Children under 12 are not admitted.",
        "Maternity ward visits": "Maternity ward: 10:00 to 12:00 and 16:00 to 19:00. One partner or relative may stay at all times.",
        "Rules for visitors": "Please clean your hands on entering and leaving. Do not visit if you have a fever, cough or stomach upset. Flowers are not allowed in intensive care.",
    }),
    "departments": ("Departments guide", "public", {
        "Dermatology": "Dermatology (department code dermatology), Block A. Skin, hair and nail problems such as rashes, acne and moles. Also called the skin clinic; a skin doctor is a dermatologist.",
        "Cardiology": "Cardiology (department code cardiology), Block A. Heart and blood pressure clinic, ECG and echo tests.",
        "ENT": "ENT (department code ent), Block B. Ear, nose and throat problems, hearing tests.",
        "General Medicine": "General Medicine (department code general_medicine), Block B. First visit for fever, tiredness, diabetes checks and general problems. Choose this department if you are not sure.",
        "Neurology": "Neurology (department code neurology), Block C. Headache clinic, nerve and memory problems.",
        "Orthopaedics": "Orthopaedics (department code orthopaedics), Block C. Bones, joints, back pain, sports injuries. Also called the bone doctor.",
        "Paediatrics": "Paediatrics (department code paediatrics), Block D. Children and adolescents up to 16 years, vaccinations. Also called the child doctor.",
        "Emergency": "Emergency Department (department code emergency), Block D, open 24 hours.",
    }),
    "insurance-policy": ("Insurance and payment policy", "public", {
        "Accepted insurance": "The hospital works with all insurers on the cashless list at the insurance desk in Block A. Please bring the insurance card and a photo id. Other policies are handled by reimbursement: pay first, then claim with the invoice.",
        "Pre-authorisation": "Planned admissions need a pre-authorisation from the insurer at least 48 hours before admission. For an emergency admission the desk requests it within 24 hours.",
        "Payment methods": "Bills can be paid by cash, card, UPI or insurance. Payment in instalments can be agreed with the billing office.",
        "Fees": "An outpatient consultation costs 600 INR. Bed charges per day: general ward 1500 INR, surgical ward 2500 INR, maternity 3000 INR, private room 6000 INR, intensive care 9000 INR.",
    }),
    "claim-rules": ("Tariff and claim rules", "staff", {
        "Outpatient claims": "An outpatient claim needs the invoice, the prescription and the insurance card. Rule DOC-01 reports every missing document.",
        "Inpatient claims": "An inpatient claim needs the invoice, the discharge summary, lab reports, the prescription, the insurance card and the pre-authorisation. Rule DOC-01 reports every missing document. Rule CHG-01 warns when there is no bed charge.",
        "Diagnosis codes": "At least one diagnosis code in ICD-10 format (a letter and two digits, for example J06 or E11.9) is required. COD-01: no code. COD-02: wrong format. Codes are entered by the billing officer from the doctor's record.",
        "High amounts": "Claims above 100000 INR need approval by a senior billing officer before submission (rule AMT-01).",
        "Bed day rule": "Every started day of a stay is charged as one bed day. The minimum is one day.",
    }),
    "triage-protocol": ("Triage protocol (synthetic)", "staff", {
        "Urgency levels": "Emergency: immediate danger, see a clinician now. Urgent: see a clinician within 2 hours. Soon: within 24 to 48 hours. Routine: next free appointment. When two levels seem possible, choose the more urgent one.",
        "Emergency red flags": "Chest pain, breathing difficulty, stroke signs, severe bleeding, loss of consciousness, seizure, severe allergic reaction, self-harm, poisoning, major trauma: always Emergency, send to the Emergency Department and tell a nurse at once.",
        "Fever": "Fever for up to 3 days with good general condition: Soon, General Medicine. Fever of 39 C or more, or longer than 3 days: Urgent, General Medicine. Children under 16: Paediatrics. A baby with fever is an emergency.",
        "Skin problems": "Rash or itching without fever: Routine, Dermatology. Spreading painful redness with fever: Urgent, Dermatology. New or changing mole: Soon, Dermatology.",
        "Joint, back and injury": "Back or joint pain for weeks: Routine, Orthopaedics. Injury with swelling and unable to put weight on the limb: Urgent, Orthopaedics. Back pain with loss of bladder control: Emergency.",
        "Ear, nose and throat": "Sore throat, blocked nose or mild earache: Routine to Soon, ENT. Severe ear pain with fever: Urgent, ENT. Sudden hearing loss: Urgent, ENT.",
        "Headache and dizziness": "Usual headache that keeps returning: Routine, Neurology. New severe headache or headache with vision change: Urgent, Neurology. Dizziness on standing: Soon, General Medicine.",
        "Heart and circulation": "Palpitations without other signs: Soon, Cardiology. Swollen ankles: Soon, Cardiology. Blood pressure check: Routine, Cardiology.",
        "Stomach and bowel": "Stomach pain, mild, less than 2 days: Soon, General Medicine. Vomiting or diarrhoea for more than 2 days or unable to keep fluids: Urgent, General Medicine. Severe sudden abdominal pain: Urgent, Emergency.",
        "Urinary and diabetes": "Burning when passing urine: Soon, General Medicine. With fever and back pain: Urgent. Diabetes follow-up: Routine, General Medicine. Very high home glucose with vomiting: Emergency.",
    }),
    "lab-reference": ("Lab reference guidance (synthetic)", "staff", {
        "How to read a result": "The reference range is the range found in most healthy people. A value slightly outside the range is common and often not important by itself. Only the treating doctor can interpret it together with the history.",
        "Blood count": "Haemoglobin carries oxygen. White cells are part of the body's defence. Platelets help the blood to clot. Values can change with infection, iron intake, pregnancy and some medicines.",
        "Potassium and sodium": "Potassium and sodium are salts that keep nerves, muscles and the heart working. Levels can change with diet, kidney function, dehydration and some medicines. Laboratories repeat unexpected potassium results because handling of the sample can raise the value.",
        "Kidney tests": "Creatinine and urea show how the kidneys clear waste. Levels change with muscle mass, fluids and some medicines.",
        "Glucose and HbA1c": "Glucose is the blood sugar at the moment of the test and changes after meals. HbA1c reflects the average of about three months.",
        "Liver tests": "ALT, AST and bilirubin are measured to look at the liver. They can change with medicines, alcohol and infections.",
        "Cholesterol": "Total and LDL cholesterol are blood fats. They are considered together with age, blood pressure and other factors.",
        "Heart and clotting tests": "Troponin is released from heart muscle and is always reviewed urgently by a doctor. INR shows how long the blood takes to clot and is used to guide anticoagulant treatment.",
        "Thyroid and inflammation": "TSH reflects thyroid activity. CRP rises with inflammation of any cause. Lactate is used in acutely unwell patients.",
    }),
}


def main() -> None:
    for name, (title, audience, sections) in DOCS.items():
        body = f"---\ntitle: {title}\naudience: {audience}\nsource: synthetic, written for Milestone 3\n---\n\n"
        body += "\n".join(f"## {h}\n{t}\n" for h, t in sections.items())
        (HERE / f"{name}.md").write_text(body, encoding="utf-8", newline="\n")
    drugs = json.loads((HERE.parent / "synthetic/drugs.json").read_text(encoding="utf-8"))
    slug = lambda a, b: f"drug-reference#interaction-{a}-{b}".replace("_", "-")
    rules = {
        "interactions": [{"a": a, "b": b, "severity": s, "effect": e, "source": slug(a, b)} for a, b, s, e in INTERACTIONS],
        "allergies": ALLERGY_CLASSES,
    }
    (HERE / "drug_rules.json").write_text(json.dumps(rules, indent=1) + "\n", encoding="utf-8", newline="\n")
    md = ["---\ntitle: Drug interaction and dosage reference (synthetic)\naudience: staff\nsource: synthetic, written for Milestone 3\n---\n"]
    for a, b, s, e in INTERACTIONS:
        names = [", ".join(d["name"] for d in drugs if d["drug_class"] == c) for c in (a, b)]
        md.append(f"## Interaction {NICE(a)} {NICE(b)}\nSeverity {s}: {e}. Applies to {names[0]} together with {names[1]}. The pharmacist "
                  "contacts the prescribing doctor before dispensing.\n")
    for allergen, classes in ALLERGY_CLASSES.items():
        names = ", ".join(d["name"] for d in drugs if d["drug_class"] in classes)
        md.append(f"## Allergy {allergen}\nPatients with a recorded {allergen} allergy must not receive: {names}. Choose another class.\n")
    for d in drugs:
        md.append(f"## Dose {d['name']}\nMaximum daily dose for adults {d['max_daily_mg']:g} mg. One unit contains {d['unit_mg']:g} mg. "
                  f"Class: {NICE(d['drug_class'])}.\n")
    (HERE / "drug-reference.md").write_text("\n".join(md), encoding="utf-8", newline="\n")
    print(f"{len(DOCS) + 1} documents")


if __name__ == "__main__":
    main()
