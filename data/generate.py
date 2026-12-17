"""Synthetic data generator (Phase 1, step 5). Fixed seed => identical output every run. No real person is represented.

    python data/generate.py        writes data/synthetic/*.json
"""
import json
import pathlib
import random

from faker import Faker

OUT = pathlib.Path(__file__).parent / "synthetic"
random.seed(2026)
fake = Faker("en_IN")
Faker.seed(2026)

DEPARTMENTS = [("cardiology", "Cardiology", "A"), ("dermatology", "Dermatology", "A"), ("ent", "ENT", "B"),
               ("general_medicine", "General Medicine", "B"), ("neurology", "Neurology", "C"),
               ("orthopaedics", "Orthopaedics", "C"), ("paediatrics", "Paediatrics", "D"),
               ("emergency", "Emergency", "D")]

# code, name, class, category, unit price INR, stock, reorder level, max daily dose mg, mg per unit
DRUGS = [
    ("DRG-PARA", "Paracetamol 500 mg", "analgesic", "analgesic", 2, 4000, 500, 4000, 500),
    ("DRG-IBUP", "Ibuprofen 400 mg", "nsaid", "analgesic", 4, 2000, 300, 2400, 400),
    ("DRG-ASPI", "Aspirin 75 mg", "antiplatelet", "cardiac", 1.5, 3000, 400, 325, 75),
    ("DRG-DICL", "Diclofenac 50 mg", "nsaid", "analgesic", 3, 1500, 250, 150, 50),
    ("DRG-AMOX", "Amoxicillin 500 mg", "penicillin", "antibiotic", 8, 1500, 250, 3000, 500),
    ("DRG-AMCL", "Amoxicillin-Clavulanate 625 mg", "penicillin", "antibiotic", 18, 900, 200, 1875, 625),
    ("DRG-AZIT", "Azithromycin 500 mg", "macrolide", "antibiotic", 22, 800, 150, 500, 500),
    ("DRG-CLAR", "Clarithromycin 500 mg", "macrolide", "antibiotic", 30, 400, 100, 1000, 500),
    ("DRG-CIPR", "Ciprofloxacin 500 mg", "fluoroquinolone", "antibiotic", 9, 900, 150, 1500, 500),
    ("DRG-DOXY", "Doxycycline 100 mg", "tetracycline", "antibiotic", 6, 700, 120, 200, 100),
    ("DRG-COTR", "Co-trimoxazole 960 mg", "sulfonamide", "antibiotic", 5, 600, 100, 1920, 960),
    ("DRG-METR", "Metronidazole 400 mg", "nitroimidazole", "antibiotic", 3, 900, 150, 1200, 400),
    ("DRG-WARF", "Warfarin 5 mg", "anticoagulant", "cardiac", 7, 500, 100, 10, 5),
    ("DRG-CLOP", "Clopidogrel 75 mg", "antiplatelet", "cardiac", 9, 900, 150, 75, 75),
    ("DRG-ATOR", "Atorvastatin 20 mg", "statin", "cardiac", 11, 1500, 250, 80, 20),
    ("DRG-SIMV", "Simvastatin 20 mg", "statin", "cardiac", 8, 600, 100, 40, 20),
    ("DRG-AMLO", "Amlodipine 5 mg", "calcium_channel_blocker", "cardiac", 4, 1800, 300, 10, 5),
    ("DRG-LISI", "Lisinopril 10 mg", "ace_inhibitor", "cardiac", 6, 900, 150, 40, 10),
    ("DRG-LOSA", "Losartan 50 mg", "arb", "cardiac", 7, 900, 150, 100, 50),
    ("DRG-METO", "Metoprolol 50 mg", "beta_blocker", "cardiac", 5, 900, 150, 200, 50),
    ("DRG-SPIR", "Spironolactone 25 mg", "potassium_sparing_diuretic", "cardiac", 6, 400, 80, 100, 25),
    ("DRG-FURO", "Furosemide 40 mg", "loop_diuretic", "cardiac", 3, 700, 120, 160, 40),
    ("DRG-METF", "Metformin 500 mg", "biguanide", "diabetes", 3, 3000, 400, 2000, 500),
    ("DRG-GLIM", "Glimepiride 2 mg", "sulfonylurea", "diabetes", 6, 900, 150, 8, 2),
    ("DRG-OMEP", "Omeprazole 20 mg", "ppi", "gastro", 5, 2000, 300, 40, 20),
    ("DRG-ONDA", "Ondansetron 4 mg", "antiemetic", "gastro", 8, 600, 100, 16, 4),
    ("DRG-CETI", "Cetirizine 10 mg", "antihistamine", "allergy", 2, 2000, 300, 10, 10),
    ("DRG-PRED", "Prednisolone 10 mg", "corticosteroid", "allergy", 4, 800, 150, 60, 10),
    ("DRG-SALB", "Salbutamol 4 mg", "bronchodilator", "respiratory", 2, 700, 120, 32, 4),
    ("DRG-SERT", "Sertraline 50 mg", "ssri", "neuro", 10, 500, 100, 200, 50),
    ("DRG-TRAM", "Tramadol 50 mg", "opioid", "analgesic", 9, 310, 300, 400, 50),
    ("DRG-LEVE", "Levetiracetam 500 mg", "antiepileptic", "neuro", 14, 500, 100, 3000, 500),
]

# code, name, group, unit, low, high, critical low, critical high, price INR
LAB_TESTS = [
    ("HGB", "Haemoglobin", "haematology", "g/dL", 12.0, 17.0, 7.0, 20.0, 150),
    ("WBC", "White cell count", "haematology", "10^9/L", 4.0, 11.0, 1.5, 30.0, 150),
    ("PLT", "Platelet count", "haematology", "10^9/L", 150, 400, 30, 1000, 150),
    ("NA", "Sodium", "biochemistry", "mmol/L", 135, 145, 120, 160, 180),
    ("K", "Potassium", "biochemistry", "mmol/L", 3.5, 5.1, 2.5, 6.5, 180),
    ("CREA", "Creatinine", "biochemistry", "mg/dL", 0.6, 1.3, None, 7.5, 200),
    ("UREA", "Blood urea", "biochemistry", "mg/dL", 15, 40, None, 200, 180),
    ("GLU", "Random glucose", "biochemistry", "mg/dL", 70, 140, 45, 450, 100),
    ("HBA1C", "HbA1c", "biochemistry", "%", 4.0, 5.7, None, None, 450),
    ("CA", "Calcium", "biochemistry", "mg/dL", 8.5, 10.5, 6.0, 13.0, 220),
    ("ALT", "Alanine aminotransferase", "liver", "U/L", 7, 56, None, 1000, 220),
    ("AST", "Aspartate aminotransferase", "liver", "U/L", 5, 40, None, 1000, 220),
    ("BILI", "Total bilirubin", "liver", "mg/dL", 0.1, 1.2, None, 15, 200),
    ("CHOL", "Total cholesterol", "lipids", "mg/dL", 100, 200, None, None, 300),
    ("LDL", "LDL cholesterol", "lipids", "mg/dL", 40, 130, None, None, 350),
    ("TROP", "Troponin I", "cardiac", "ng/mL", 0.0, 0.04, None, 0.4, 900),
    ("INR", "INR", "coagulation", "ratio", 0.8, 1.2, None, 5.0, 300),
    ("TSH", "Thyroid stimulating hormone", "endocrine", "mIU/L", 0.4, 4.0, None, None, 400),
    ("CRP", "C-reactive protein", "immunology", "mg/L", 0, 10, None, None, 350),
    ("LACT", "Lactate", "biochemistry", "mmol/L", 0.5, 2.0, None, 4.0, 500),
]

ALLERGENS = ["penicillin", "sulfonamide", "nsaid", "macrolide", "latex", "peanut"]
WARDS = [("general", "General Ward", 40, 1500), ("surgical", "Surgical Ward", 24, 2500), ("icu", "Intensive Care", 10, 9000),
         ("maternity", "Maternity Ward", 16, 3000), ("private", "Private Rooms", 12, 6000)]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    patients = []
    for i in range(1, 201):
        g = random.choice(["female", "male"])
        name = fake.name_female() if g == "female" else fake.name_male()
        patients.append({
            "id": f"P-{i:04d}", "name": name, "gender": g,
            "dob": fake.date_of_birth(minimum_age=1, maximum_age=88).isoformat(),
            "phone": f"+91-00000-{10000 + i}",  # deliberately unassignable range
            "email": f"patient{i}@example.invalid",
            "address": f"{random.randint(1, 250)} Sample Street, Testnagar",
            "insurance_id": f"INS-TEST-{700000 + i}" if random.random() < 0.7 else None,
            "language": random.choice(["en", "en", "hi", "ta"]), "reminder_channel": random.choice(["sms", "email"]),
            "allergies": random.sample(ALLERGENS, k=random.choice([0, 0, 0, 1, 1, 2])),
        })
    patients[0]["allergies"], patients[1]["allergies"], patients[2]["allergies"] = ["penicillin"], [], ["sulfonamide"]
    patients[0]["insurance_id"] = "INS-TEST-700001"
    doctors = [{"id": f"D-{n:02d}", "name": f"Dr. {fake.name_female() if n % 2 else fake.name_male()}", "department": d[0]}
               for n, d in enumerate((d for d in DEPARTMENTS for _ in range(3)), start=1)]
    users = [{"username": f"patient{i}", "role": "patient", "patient_id": f"P-{i:04d}"} for i in range(1, 201)]
    users += [{"username": f"doctor{i}", "role": "doctor", "doctor_id": f"D-{i:02d}"} for i in range(1, 25)]
    users += [{"username": u, "role": r} for u, r in [
        ("receptionist1", "receptionist"), ("nurse1", "nurse"), ("labtech1", "lab_technician"),
        ("pharmacist1", "pharmacist"), ("billing1", "billing_officer"), ("admin1", "administrator"), ("sre1", "sre")]]
    data = {
        "patients": patients, "doctors": doctors, "users": users,
        "departments": [{"code": c, "name": n, "block": b} for c, n, b in DEPARTMENTS],
        "drugs": [dict(zip(("id", "name", "drug_class", "category", "unit_price", "stock", "reorder_level",
                            "max_daily_mg", "unit_mg"), d, strict=True)) for d in DRUGS],
        "lab_tests": [dict(zip(("code", "name", "test_group", "unit", "low", "high", "crit_low", "crit_high", "price"), t,
                               strict=True)) for t in LAB_TESTS],
        "wards": [{"code": c, "name": n, "beds": b, "daily_rate": r} for c, n, b, r in WARDS],
        "tariff": [{"code": "CONSULT-OPD", "description": "Outpatient consultation", "price": 600},
                   {"code": "CONSULT-IPD", "description": "Inpatient consultant fee", "price": 1500}]
                  + [{"code": f"LAB-{t[0]}", "description": t[1], "price": t[8]} for t in LAB_TESTS]
                  + [{"code": f"BED-{w[0].upper()}", "description": f"{w[1]}, per day", "price": w[3]} for w in WARDS],
    }
    for k, v in data.items():
        (OUT / f"{k}.json").write_text(json.dumps(v, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"{k}: {len(v)}")


if __name__ == "__main__":
    main()
