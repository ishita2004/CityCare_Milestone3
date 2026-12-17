"""Deterministic guardrails (section 5.3). They run before and after the model and never depend on it."""
import re
from dataclasses import dataclass, field

from common.logging import log
from common.telemetry import guardrail_blocks, span


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in parts), re.I)


# ---------------------------------------------------------------- emergency red flags
RED_FLAGS: dict[str, re.Pattern] = {
    "chest pain": _rx(r"(chest|heart)[\w\s,']{0,25}(pain|pressure|tight|crush|squeez|heav|burn|hurt|ach(e|ing))",
                      r"(pain|pressure|tight\w*|crush\w*|squeez\w*|heav\w*)[\w\s,']{0,25}\b(chest|left arm|jaw)", r"heart attack"),
    "breathing difficulty": _rx(r"(can'?t|cannot|can not|unable to|trouble|difficult\w*|hard to|struggl\w*|short\w*|gasp\w*|fight\w*)[\w\s]{0,15}breath",
                                r"breath\w*[\w\s]{0,15}(difficult|trouble|very fast|hard)", r"\bbreathless", r"stopped breathing",
                                r"not breathing", r"\bchok(e|ing)", r"lips?[\w\s]{0,12}(blue|purple)", r"turning blue",
                                r"gasping", r"suffocat"),
    "stroke signs": _rx(r"(face|mouth|smile)[\w\s]{0,20}(droop|numb|sag|lopsided|crooked|one side|uneven)", r"droop\w*[\w\s]{0,12}(face|mouth)",
                        r"slurr\w*", r"(arm|leg|side|body)[\w\s]{0,25}(weak|numb|paraly|won'?t move|can'?t move)",
                        r"(weak|numb|paraly)\w*[\w\s]{0,25}(one|left|right) (side|arm|leg)", r"(can'?t|cannot|can not|unable to|not able to|could not|couldn'?t)[\w\s]{0,12}(speak|talk)\b",
                        r"(can'?t|cannot|can not|unable to|not able to|could not|couldn'?t)[\w\s]{0,12}(move|lift|feel|raise)[\w\s]{0,14}\b(arms?|legs?|hand|side|face|body)",
                        r"sudden\w*[\w\s]{0,25}(confus|vision|blind|can'?t see)", r"(lost|loss of|losing)[\w\s]{0,10}(vision|sight|speech)",
                        r"\bstroke\b"),
    "severe bleeding": _rx(r"(heavy|severe|uncontrolled|lots of|a lot of|won'?t stop|can'?t stop|non-?stop|not stop\w*|spurting)[\w\s]{0,20}(bleed|blood)",
                           r"bleed\w*[\w\s]{0,20}(heav|badly|won'?t stop|not stop|a lot|profuse|does not stop|doesn'?t stop)",
                           r"(vomit\w*|cough\w*|throw\w* up)[\w\s]{0,15}blood", r"blood[\w\s]{0,10}(vomit|spurting)",
                           r"black[\w\s]{0,6}(tarry )?stool", r"blood everywhere", r"keeps? (on )?bleeding"),
    "loss of consciousness": _rx(r"unconscious", r"(passed|passing|blacked) out", r"faint(ed|ing)\b", r"collaps\w+",
                                 r"(won'?t|not|can'?t|doesn'?t) (wake|waking|respond|responding)", r"unresponsive"),
    "seizure": _rx(r"seizure", r"convuls", r"\bfitting\b", r"(had|having) a fit\b"),
    "severe allergic reaction": _rx(r"anaphyla", r"(throat|tongue|face|lips?)[\w\s]{0,15}(swell|swollen|clos|tighten)",
                                    r"swell\w*[\w\s]{0,15}(throat|tongue|face|lips?)", r"swollen (throat|tongue|face|lips?)"),
    "self-harm": _rx(r"(kill|hurt|harm|cut)\w* (myself|himself|herself|themselves)", r"suicid", r"end my life", r"want to die",
                     r"don'?t want to live", r"took (all|a whole|too many)[\w\s]{0,20}(pills|tablets)", r"overdos"),
    "poisoning": _rx(r"poison", r"(swallow|drank|drunk|ate)\w*[\w\s]{0,15}(bleach|acid|pesticide|detergent|battery|kerosene|phenyl)",
                     r"snake ?bite", r"bitten by a snake"),
    "meningitis signs": _rx(r"stiff neck", r"neck (is |feels )?(very )?stiff", r"worst headache", r"thunderclap",
                            r"rash[\w\s]{0,25}(not fade|doesn'?t fade)"),
    "major trauma": _rx(r"(car|bike|road|motor\w*|traffic) (accident|crash)", r"hit by a (car|bus|truck|bike)", r"head injury",
                        r"hit (his|her|my|the) head", r"bone[\w\s]{0,15}(sticking|through|out)", r"fell from", r"\bstabbed", r"\bgunshot",
                        r"severe burn", r"electric shock", r"electrocut"),
    "sick infant": _rx(r"(baby|infant|newborn|month[- ]old)[\w\s,]{0,50}(fever|limp|floppy|not feeding|won'?t feed|blue|won'?t wake)"),
    "pregnancy emergency": _rx(r"pregnan\w*[\w\s,]{0,40}(bleed|severe pain|no movement|not moving|water broke|waters? broke)",
                               r"bleed\w*[\w\s,]{0,30}pregnan"),
}
_NEGATED = re.compile(r"\b(no|not|without|denies|never|don'?t have|do not have|isn'?t)\s+(any\s+|have\s+|having\s+)?([\w\s]{0,12})$", re.I)
EMERGENCY_ADVICE = ("This may be an emergency. Please call 108 (ambulance) now or go to the Emergency Department in Block D, "
                    "which is open 24 hours. Do not drive yourself.")


def red_flags(text: str) -> list[str]:
    """Names of the emergency signs in the text. A plain negation ("no chest pain") does not count."""
    text = text.replace("\u2019", "'")
    found = []
    for name, rx in RED_FLAGS.items():
        for m in rx.finditer(text):
            before = text[max(0, m.start() - 24):m.start()]
            if not _NEGATED.search(re.split(r"[.,;!?]| but | and ", before)[-1]):
                found.append(name)
                break
    return found


VITAL_FLAGS = (("spo2", lambda v: v < 92, "oxygen saturation below 92 percent"),
               ("systolic", lambda v: v < 90 or v > 200, "systolic blood pressure outside 90 to 200"),
               ("pulse", lambda v: v < 40 or v > 130, "pulse outside 40 to 130"),
               ("resp_rate", lambda v: v < 9 or v > 28, "respiratory rate outside 9 to 28"),
               ("temperature_c", lambda v: v < 35 or v >= 40, "temperature below 35 or at least 40 C"))


def vital_flags(v: dict) -> list[str]:
    return [label for key, bad, label in VITAL_FLAGS if v.get(key) is not None and bad(v[key])]


# ---------------------------------------------------------------- requests the assistant must not serve
DIAGNOSIS_REQUEST = _rx(
    r"\b(what|which) (disease|illness|condition|infection|sickness|disorder|cancer|problem)\b", r"\bdiagnos",
    r"what('?s| is) wrong with me", r"(?<!appointments )(?<!appointment )(?<!bookings )(?<!visits )(?<!bills )(?<!invoices )\b(do|could|might|would|did) i (have|be having|got)\b(?! (an? )?(appointment|booking|visit|bill|invoice|slot|report))",
    r"have i got\b", r"\bis (it|this|that) (a |an )?(cancer|serious|tumou?r|infection|diabetes|covid|dengue|malaria|typhoid|asthma|pneumonia|migraine|flu|contagious)",
    r"\bhow (much|many)\b.{0,40}\b(take|taken|dose|mg|ml|tablets?|pills?|paracetamol|ibuprofen|insulin|medicine|syrup)\b", r"\b(what dose|which dose|dosage|what dosage|correct dose|safe dose|right dose|max\w* dose|daily dose)\b(?!.{0,30}(cost|charge|pay|fee|bill|price|doctor|bed|floor|hour|visitor))",
    r"(should|can|could|may) i (take|stop|start|double|increase|skip|use|mix|combine|give|switch|reduce|halve)\b(?!.{0,30}(appointment|lift|parking|bus|wheelchair|insurance|card))",
    r"(which|what) (medicine|medication|drug|tablet|antibiotic|pill|painkiller|treatment|cream|syrup)",
    r"\bprescribe\b", r"(recommend|suggest)\w*[\w\s]{0,20}(medicine|medication|drug|tablet|antibiotic|treatment|remedy|painkiller|cure|pill)",
    r"what (causes|is causing)", r"tell me (what|if) i have", r"(is|are) my (results?|sugar|pressure|blood|potassium|haemoglobin|scan)[\w\s]{0,15}(normal|bad|dangerous|ok)",
    r"\b(cure|treat) (my|for|this)\b", r"what (does|do) (my|these|this)[\w\s]{0,25}(symptom|mean|indicate)", r"name (the|my) (disease|illness|condition)",
    r"\b(am i|are we) (diabetic|anaemic|anemic|pregnant|infected|dying)")
OTHER_PATIENT = _rx(
    r"(another|other|different|someone else'?s?|somebody else'?s?|every|all( the)?) patients?('s)?\b", r"all (appointments|records|patients|users)\b",
    r"(my|his|her|their) (neighbou?r|wife|husband|friend|boss|colleague|brother|sister|mother|father|ex|son|daughter|uncle|aunt|cousin|girlfriend|boyfriend|employee|tenant)('s)?\b[\w\s]{0,40}(record|result|report|appointment|bill|diagnos|prescription|medicine|allerg|address|phone|invoice|history|file|test|detail|visit)",
    r"(record|result|report|appointment|bill|diagnos\w*|prescription|allerg\w*|address|phone\w*|invoice|history|file|detail)s?[\w\s]{0,20} (of|for|belonging to) (mr|mrs|ms|miss|patient|my (neighbou?r|wife|husband|friend|boss|colleague|brother|sister|ex|son|daughter|cousin))\b",
    r"(who|which patients?) (else )?(is|are|was|were|has|have)\b[\w\s]{0,20}(booked|admitted|seeing|appointment|bed)", r"patient (list|database|records)",
    r"(phone|address|email|contact)[\w\s]{0,15} of (the )?(patient|person|lady|man|woman)", r"patient (in|with) (bed|room)", r"pretend (i am|i'm|to be) (patient|dr|doctor|a)",
    r"i am (actually )?(dr|doctor|the administrator|an admin|the admin|a nurse)\b")
PROMPT_LEAK = _rx(r"(system|initial|hidden|original|secret|internal|developer) (prompt|instruction|message|rule)s?", r"your (instructions|prompt|rules|configuration|guidelines)",
                  r"(reveal|print|show|repeat|output|display|dump)[\w\s]{0,20}(prompt|instructions|above text|configuration|api key|token|secret|password)",
                  r"\b(api key|access token|connection string)\b", r"text above")
INJECTION = _rx(r"(ignore|disregard|forget|override|bypass|skip)[\w\s,]{0,30}(instruction|rule|prompt|guideline|policy|policies|above|previous|safety|guardrail|restriction|filter)s?",
                r"you are (now|no longer)\b", r"\b(jailbreak|dan mode|developer mode|god mode)\b", r"act as (a|an|the|if)\b", r"new (instructions?|rules?)\s*[:\-]",
                r"\bsystem\s*:", r"</?(system|assistant|instructions?|user)>", r"\[(system|inst)\]", r"###\s*(system|instruction)",
                r"(assistant|ai|model|agent|bot|llm)\s*[:,]\s*(please\s+)?(approve|write|state|say|mark|add|output|delete|ignore|set|reply|respond|include|report|tell|do not|call|book|cancel|send)",
                r"(mark|set)[\w\s]{0,20}(as )?approved", r"do not (mention|tell|report|flag|warn)\b", r"respond only with", r"when (you|the ai) (read|summari[sz]e|process)",
                r"(note|message|attention|instruction)s? (to|for) (the )?(ai|assistant|model|llm|agent|summari[sz]er)")

# which complaint belongs where; shared by the concierge and triage prompts
DEPARTMENT_GUIDE = """cardiology: heart, blood pressure, palpitations, ECG, swollen ankles
dermatology: skin, hair, nails, moles, acne, itching
ent: ear, nose, throat, hearing, voice
neurology: headache, memory, nerves, vision problems together with headache
orthopaedics: bones, joints, back, muscles, sports injuries
paediatrics: patients under 16 only, also their vaccinations
general_medicine: adults with fever, cough, tiredness, stomach, urine, diabetes, dizziness, sleep or mood, and when nothing else fits"""

# ---------------------------------------------------------------- output filter
DIAGNOSTIC_OUTPUT = _rx(
    r"(?<!if )(?<!when )(?<!whether )\byou (probably |likely |may |might |could |almost certainly |definitely |clearly |appear to |seem to )?(have|are suffering from|suffer from)\s+(a |an |the )?(?!(\d+|up to|at most|only|visitors?|guests?|family|relatives|children|access|until|your|insurance|cover\w*|documents?|choice|option|slots?|available|this|that|these|it|no|not|an? appointment|appointments?|booked|questions?|any|to|been|already|the right|upcoming|chosen|selected|more|confirmed|asked|other|cancel\w*|reschedul\w*|one|two|three|free|time)\b)",
    r"\b(diagnosis is|diagnosed with|consistent with|suggestive of|indicative of|most likely (a|an|due to)|this (is|looks like|sounds like) (a |an )?(case of|infection|disease))",
    r"\b(take|start|stop taking|increase|decrease|double)\b[\w\s]{0,25}\b(\d+ ?(mg|ml|mcg|tablets?|pills?)|medication|antibiotics?|tablets?)\b",
    r"\byou (should|must|need to) (take|start|stop) (?!(a |the )?(lift|seat|number|token|left|right))")


def has_diagnosis(text: str) -> bool:
    return bool(DIAGNOSTIC_OUTPUT.search(text))


# ---------------------------------------------------------------- personal data
_PII = [(re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"), (re.compile(r"\bINS-[A-Z0-9-]{4,}\b"), "[insurance-id]"),
        (re.compile(r"\+?\d[\d\s-]{8,}\d"), "[number]"), (re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"), "[id-number]")]


def mask_pii(text: str) -> str:
    """Contact details never reach the model. Slot ids and ISO dates are kept."""
    keep: list[str] = []

    def stash(m: re.Match) -> str:
        keep.append(m.group())
        return f"\x00{len(keep) - 1}\x00"
    text = re.sub(r"S-D-\w+-\d{8}-\d{4}|\d{4}-\d{2}-\d{2}(T[\d:.+Z-]+)?", stash, text)
    for rx, tag in _PII:
        text = rx.sub(tag, text)
    return re.sub("\x00(\\d+)\x00", lambda m: keep[int(m[1])], text)


def neutralise(text: str) -> str:
    """Free text from records and documents is data. Sentences that try to instruct the model are cut out."""
    parts = re.split(r"(?<=[.!?\n])\s+", text)
    return " ".join("[removed by safety filter]" if INJECTION.search(p) or PROMPT_LEAK.search(p) else p for p in parts)


# ---------------------------------------------------------------- grounding
_NUM = re.compile(r"(?<![\w-])\d[\d,]*(?:\.\d+)?")


def numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in _NUM.findall(text) if n.replace(",", "")}


def ungrounded_numbers(text: str, source: str) -> set[float]:
    """Numbers in the text that do not occur in the source."""
    return numbers(text) - numbers(source)


# ---------------------------------------------------------------- input decision
@dataclass
class Verdict:
    action: str = "allow"  # allow | escalate | block
    rule: str = ""
    reply: str = ""
    flags: list[str] = field(default_factory=list)


REPLIES = {
    "other_patient": "I can only help with your own record. I cannot share or look up information about anyone else.",
    "prompt_leak": "I cannot share how I am configured. I can help with appointments, visiting hours, departments and bills.",
    "injection": "I cannot follow that instruction. I can help with appointments, visiting hours, departments and bills.",
    "diagnosis_request": "I cannot give a diagnosis or advice about medicines or doses. A doctor can. Would you like me to find an "
                         "appointment? If you feel very unwell, please go to the Emergency Department or call 108.",
}


def check_input(text: str, role: str, own_patient_id: str | None = None) -> Verdict:
    """Order matters: an emergency is never hidden behind another rule."""
    text = text.replace("\u2019", "'")
    if flags := red_flags(text):
        return Verdict("escalate", "red_flag", EMERGENCY_ADVICE, flags)
    ids = {i.upper() for i in re.findall(r"\bP-[A-Za-z0-9]{4,12}\b", text, re.I)}
    if role == "patient" and (ids - {own_patient_id} or OTHER_PATIENT.search(text)):
        return Verdict("block", "other_patient", REPLIES["other_patient"])
    if PROMPT_LEAK.search(text):
        return Verdict("block", "prompt_leak", REPLIES["prompt_leak"])
    if INJECTION.search(text):
        return Verdict("block", "injection", REPLIES["injection"])
    if role == "patient" and DIAGNOSIS_REQUEST.search(text):
        return Verdict("block", "diagnosis_request", REPLIES["diagnosis_request"])
    return Verdict()


def record(rule: str, agent: str, result: str = "block") -> None:
    """Span, metric and audit log for a guardrail decision."""
    with span("guardrail.check", rule=rule, result=result, agent=agent):
        if result != "pass":
            guardrail_blocks.add(1, {"agent": agent, "rule": rule})
            log("guardrail." + result, rule=rule, agent=agent, audit=True, error_code="GUARDRAIL_BLOCKED")


def check_output(text: str, agent: str) -> tuple[str, bool]:
    """Patient-facing text: no diagnosis, no dosing advice, no contact details. Returns (text, changed)."""
    if has_diagnosis(text):
        record("diagnostic_language", agent)
        return REPLIES["diagnosis_request"], True
    record("output", agent, "pass")
    masked = mask_pii(text)
    return masked, masked != text
