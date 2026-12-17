"""Fills the hospital with a synthetic working day through the public API, for demos and screenshots.
python scripts/demo_day.py --base <url>      Uses seeded, made-up patients only."""
import argparse
import datetime as dt
import os
import sys
import time

import httpx

PASSWORD = os.environ.get("SEED_PASSWORD", "SmartHosp#2026")
WARDS = {"general": 19, "surgical": 11, "icu": 8, "maternity": 7, "private": 9}


class Api:
    def __init__(self, base: str) -> None:
        self.http, self.base, self.tokens = httpx.Client(timeout=60), base + "/v1", {}

    def __call__(self, user: str, method: str, path: str, body: dict | None = None, quiet: bool = False):
        for _ in range(40):
            if user not in self.tokens:
                r = self.http.post(self.base + "/auth/login", json={"username": user, "password": PASSWORD})
                if r.status_code == 429:
                    time.sleep(2)
                    continue
                self.tokens[user] = r.raise_for_status().json()["access_token"]
            r = self.http.request(method, self.base + path, json=body, headers={"authorization": "Bearer " + self.tokens[user]})
            if r.status_code != 429:
                break
            time.sleep(1.5)
        if r.status_code >= 400:
            if not quiet:
                print("  skipped", method, path.split("?")[0], r.status_code, r.text[:140])
            return None
        return r.json() if r.content else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8088")
    c = Api(ap.parse_args().base)

    occupancy = c("nurse1", "GET", "/wards/occupancy") or sys.exit("not reachable")
    have, n = {w["ward"]: w for w in occupancy["items"]}, 20
    for ward, want in WARDS.items():
        if ward not in have:
            continue
        for _ in range(max(0, min(want, have[ward]["free"]) - have[ward]["occupied"])):
            n += 1
            c("nurse1", "POST", "/admissions", {"patient_id": f"P-{n:04d}", "doctor_id": f"D-{1 + n % 8:02d}", "ward": ward}, quiet=True)

    # visits: some are checked in and wait, others are still expected
    day, slots = dt.datetime.now(dt.UTC), []
    for plus in range(4):
        date = (day + dt.timedelta(days=plus)).date().isoformat()
        for dep in ("general_medicine", "dermatology", "cardiology", "orthopedics"):
            slots += [(dep, s) for s in (c("receptionist1", "GET", f"/slots/search?department={dep}&date={date}&limit=3", quiet=True) or {"items": []})["items"][:3]]
    visits = []
    for i, (_, s) in enumerate(slots[:20]):
        a = c("receptionist1", "POST", "/appointments", {"slot_id": s["slot_id"], "patient_id": f"P-{80 + i:04d}", "channel": "reception"}, quiet=True)
        if a:
            visits.append(a)
    for a in visits[:7]:
        c("receptionist1", "POST", f"/appointments/{a['id']}/checkin")
    time.sleep(8)  # the encounters are opened by events

    waiting = (c("nurse1", "GET", "/encounters?status=waiting") or {"items": []})["items"]
    for i, e in enumerate(waiting[:8]):
        c("nurse1", "POST", f"/encounters/{e['id']}/vitals", {"temperature_c": 36.8 + i % 3 * .5, "pulse": 74 + 3 * i, "systolic": 118 + 2 * i, "diastolic": 78, "spo2": 98 - i % 3, "resp_rate": 16})

    # one doctor at work: a full record, an open lab order and a prescription
    mine = (c("doctor4", "GET", "/encounters?mine=true&status=waiting") or {"items": []})["items"]
    drugs = (c("doctor4", "GET", "/stock") or {"items": []})["items"]
    drugs = [d for d in drugs if d["name"].startswith(("Paracetamol 500", "Cetirizine"))] or drugs
    inpatients = (c("doctor4", "GET", "/encounters?mine=true&status=in_consultation") or {"items": []})["items"]
    for n, e in enumerate(inpatients[:3]):
        o = c("doctor4", "POST", f"/encounters/{e['id']}/orders", {"tests": ["K"] if n else ["HGB", "K"]}, quiet=True)
        if o and n == 0:
            time.sleep(5)
            c("labtech1", "POST", f"/lab/orders/{o['id']}/sample", quiet=True)
    mine = mine[:max(1, min(3, len(mine) - 1))]  # somebody still waits
    for i, e in enumerate(mine):
        c("doctor4", "POST", f"/encounters/{e['id']}/start")
        c("doctor4", "POST", f"/encounters/{e['id']}/notes", {"kind": "complaints", "text": "Itchy red patches on both arms for two weeks."})
        c("doctor4", "POST", f"/encounters/{e['id']}/notes", {"kind": "diagnosis", "text": "Contact dermatitis."})
        o = c("doctor4", "POST", f"/encounters/{e['id']}/orders", {"tests": ["HGB", "K"]})
        if drugs:
            c("doctor4", "POST", "/prescriptions", {"encounter_id": e["id"], "items": [{"drug_id": drugs[0]["id"], "dose_mg": 500 if "500" in drugs[0]["name"] else 10, "times_per_day": 2, "days": 5, "quantity": 10}]}, quiet=True)
        if o and i == 0:
            time.sleep(6)
            c("labtech1", "POST", f"/lab/orders/{o['id']}/sample")
            c("labtech1", "POST", f"/lab/orders/{o['id']}/results", {"results": [{"code": "HGB", "value": 10.9}, {"code": "K", "value": 4.2}]})
    total = (c("nurse1", "GET", "/wards/occupancy") or occupancy)["total"]
    print(f"{total['occupied']} of {total['beds']} beds occupied, {len(visits)} visits booked, {len(waiting)} people waiting, {len(mine)} consultations opened")


if __name__ == "__main__":
    main()
