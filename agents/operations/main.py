"""Operations Agent (L1): daily brief and surge warnings. Every figure carries the tool or query it came from."""
import asyncio

from guardrails import rules
from pydantic import BaseModel

from base import llm
from base.agent import Agent, Reply
from common.auth import User
from common.errors import AppError
from common.logging import warn

LIMITS = {"occupancy": 0.85, "wait_min": 45, "no_show": 0.20}


class Brief(BaseModel):
    text: str


SYSTEM = """You write the daily operations brief for a hospital administrator: at most 120 words, plain text, no headings.
Cover occupancy, waiting times, no-show rate and stock, then the warnings. Use only the figures given, written exactly as given. Do not calculate new numbers or guess causes."""


def figures(occ: dict, wait: dict, appt: dict, stock: dict, metrics: dict) -> list[dict]:
    out = []
    add = lambda label, value, source: out.append({"label": label, "value": value, "source": source})  # noqa: E731
    if occ:
        add("Beds occupied", f"{occ['total']['occupied']} of {occ['total']['beds']}", "get_occupancy")
        add("Bed occupancy", f"{occ['total']['ratio']:.1%}", "get_occupancy")
        for w in occ["items"]:
            add(f"Occupancy {w['name']}", f"{w['ratio']:.1%}", "get_occupancy")
    for d, v in (wait or {}).get("waiting_now", {}).items():
        add(f"Waiting now {d}", f"{v['patients']} patients, longest {v['longest_wait_min']:g} min", "get_waiting_times")
    for d, v in (wait or {}).get("last_24h", {}).items():
        add(f"Average wait last 24 h {d}", f"{v['avg_wait_min']:g} min for {v['seen']} patients", "get_waiting_times")
    if appt:
        add("No-show rate, last 7 days", f"{appt['no_show_rate']:.1%}", "get_appointment_stats")
        add("Appointments, next 24 h", str(appt["upcoming_24h"]), "get_appointment_stats")
    if stock:
        low = stock["items"]
        add("Medicines at or below reorder level", str(len(low)), "get_stock_alerts")
        for i in low[:5]:
            add(f"Stock {i['name']}", f"{i['stock']} left, reorder level {i['reorder_level']}", "get_stock_alerts")
    for m in (metrics or {}).get("items", []):
        add(m["label"], m["value"], f"query_metrics:{m['query']}")
    return out


def surge_warnings(occ: dict, wait: dict, appt: dict) -> list[dict]:
    w = []
    for x in (occ or {}).get("items", []):
        if x["ratio"] >= LIMITS["occupancy"]:
            w.append({"rule": "occupancy", "message": f"{x['name']} is at {x['ratio']:.1%} occupancy with {x['free']} free beds",
                      "recommendation": "Review planned discharges and hold elective admissions for this ward"})
    for d, v in (wait or {}).get("waiting_now", {}).items():
        if v["longest_wait_min"] >= LIMITS["wait_min"] or v["patients"] >= 10:
            w.append({"rule": "waiting", "message": f"{d.replace('_', ' ')}: {v['patients']} patients waiting, longest {v['longest_wait_min']:g} min",
                      "recommendation": "Open an extra clinic room or move a doctor to this department"})
    if (appt or {}).get("no_show_rate", 0) >= LIMITS["no_show"]:
        w.append({"rule": "no_show", "message": f"No-show rate is {appt['no_show_rate']:.1%}",
                  "recommendation": "Call patients without a confirmed reminder and use the waiting list"})
    return w


class Operations(Agent):
    name = "operations"
    title = "Operations Agent"
    description = "Daily operations brief and surge warnings from live aggregates. Advisory only."
    skills = ["daily_brief"]
    roles = ("administrator",)
    tools = {"get_occupancy": "bed", "get_waiting_times": "emr", "get_appointment_stats": "appointment", "get_stock_alerts": "pharmacy",
             "query_metrics": "gateway"}

    async def run(self, task: str, inp: dict, user: User) -> Reply:
        async def safe(name: str, **kw) -> dict:
            try:
                return await self.tool(name, **kw)
            except AppError as e:
                warn("agent.partial_data", agent=self.name, tool=name, error_code=e.code)
                missing.append(name)
                return {}
        missing: list[str] = []
        # parallel fan-out: one slow source does not delay the others
        occ, wait, appt, stock, met = await asyncio.gather(safe("get_occupancy"), safe("get_waiting_times"), safe("get_appointment_stats"),
                                                           safe("get_stock_alerts"), safe("query_metrics"))
        figs, warnings = figures(occ, wait, appt, stock, met), surge_warnings(occ, wait, appt)
        if not figs:
            raise AppError("DEP_UNAVAILABLE", "no operational data is available")
        facts = "\n".join(f"- {f['label']}: {f['value']}" for f in figs) + "\nWarnings:\n" + (
            "\n".join(f"- {w['message']}. {w['recommendation']}" for w in warnings) or "- none")
        head = [f for f in figs if f["label"] in ("Beds occupied", "Bed occupancy", "No-show rate, last 7 days", "Medicines at or below reorder level")]
        text, used = "Today: " + "; ".join(f"{f['label']} {f['value']}" for f in head) + ". " + (
            " ".join(f"{w['message']}. {w['recommendation']}." for w in warnings) or "No surge warnings."), False
        try:
            b = await llm.structured(self.name, SYSTEM, facts, Brief)
            if rules.ungrounded_numbers(b.text, facts):
                rules.record("ungrounded_number", self.name)
            else:
                text, used = b.text.strip(), True
        except AppError as e:
            if not e.code.startswith("LLM") and e.code != "GUARDRAIL_BLOCKED":
                raise
        if missing:
            text += f" Not available at the moment: {', '.join(missing)}."
        return Reply(text=text, used_model=used, sources=sorted({f["source"] for f in figs}),
                     data={"figures": figs, "warnings": warnings, "unavailable": missing})


app = Operations().build_app()
