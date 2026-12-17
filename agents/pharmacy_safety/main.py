"""Pharmacy Safety Agent (L1): interaction, allergy, dose and stock warnings with a cited source. The pharmacist decides.

Warnings come from structured rules, so none can be missed or invented by a model. The knowledge base supplies the citation
text, and the model only writes a one-paragraph briefing of the warnings that were found.
"""
import itertools
import json

from guardrails import rules
from pydantic import BaseModel
from rag.knowledge import DIR, chunks

from base import llm
from base.agent import Agent, Reply
from common.auth import User
from common.errors import AppError

RULES = json.loads((DIR / "drug_rules.json").read_text(encoding="utf-8"))


def nice(c: str) -> str:
    return c.replace("_", " ")


def check(items: list[dict], drugs: dict[str, dict], allergies: list[str]) -> list[dict]:
    """items: prescription lines; drugs: id -> class, limits and stock."""
    from rag.knowledge import slug
    out = []
    for a, b in itertools.combinations(items, 2):
        da, dbb = drugs[a["drug_id"]], drugs[b["drug_id"]]
        for r in RULES["interactions"]:
            if sorted((da["drug_class"], dbb["drug_class"])) == sorted((r["a"], r["b"])):
                out.append({"type": "interaction", "severity": r["severity"], "source": r["source"], "drugs": [da["id"], dbb["id"]],
                            "message": f"{da['name']} with {dbb['name']}: {r['effect']}"})
    for i in items:
        d = drugs[i["drug_id"]]
        for al in allergies:
            if d["drug_class"] in RULES["allergies"].get(al, [al]):
                out.append({"type": "allergy", "severity": "severe", "source": f"drug-reference#allergy-{slug(al)}", "drugs": [d["id"]],
                            "message": f"{d['name']} conflicts with the recorded {al} allergy"})
        daily = i["dose_mg"] * i["times_per_day"]
        if daily > d["max_daily_mg"]:
            out.append({"type": "dose", "severity": "severe", "source": f"drug-reference#dose-{slug(d['name'])}", "drugs": [d["id"]],
                        "message": f"{d['name']}: {daily:g} mg a day is above the maximum of {d['max_daily_mg']:g} mg"})
        if d["stock"] < i["quantity"]:
            out.append({"type": "stock", "severity": "moderate", "source": "pharmacy-stock", "drugs": [d["id"]],
                        "message": f"{d['name']}: only {d['stock']} in stock, {i['quantity']} prescribed"})
    return sorted(out, key=lambda w: w["severity"] != "severe")


class Briefing(BaseModel):
    text: str


SYSTEM = """You brief a hospital pharmacist. Summarise the listed warnings in at most 60 words, most severe first.
Use only the warnings given. Do not add warnings, do not recommend a specific alternative medicine or dose, do not decide. The pharmacist decides."""


class PharmacySafety(Agent):
    name = "pharmacy-safety"
    title = "Pharmacy Safety Agent"
    description = "Checks prescriptions for interactions, allergies, dose limits and stock, with cited sources."
    skills = ["check_prescription"]
    roles = ("pharmacist",)
    tools = {"get_prescription_items": "emr", "get_allergies": "emr", "check_stock": "pharmacy", "save_prescription_warnings": "pharmacy"}

    async def run(self, task: str, inp: dict, user: User) -> Reply:
        rx = await self.tool("get_prescription_items", prescription_id=inp["prescription_id"])
        al = [a["allergen"] for a in (await self.tool("get_allergies", patient_id=rx["patient_id"]))["items"]]
        drugs = {d["id"]: d for d in (await self.tool("check_stock", drug_ids=[i["drug_id"] for i in rx["items"]]))["items"]}
        warnings = check(rx["items"], drugs, al)
        text = {c["source"]: c["content"] for c in chunks()}
        for w in warnings:
            w["citation"] = text.get(w["source"], "Current stock level")
        await self.tool("save_prescription_warnings", prescription_id=rx["id"], warnings=warnings)
        brief, used = "No warnings were found. Please verify the prescription as usual.", False
        if warnings:
            brief = " ".join(f"{n}. {w['message']}." for n, w in enumerate(warnings, 1))
            try:
                facts = "\n".join(f"- {w['severity']} {w['type']}: {w['message']}" for w in warnings)
                b = await llm.structured(self.name, SYSTEM, facts, Briefing)
                if not rules.ungrounded_numbers(b.text, facts):
                    brief, used = b.text.strip(), True
            except AppError as e:
                if not e.code.startswith("LLM") and e.code != "GUARDRAIL_BLOCKED":
                    raise
        return Reply(text=brief, used_model=used, sources=sorted({w["source"] for w in warnings}),
                     data={"prescription_id": rx["id"], "warnings": warnings})


app = PharmacySafety().build_app()
