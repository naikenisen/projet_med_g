# Analyses a patient's prescription with the LLM.

import argparse
import json
import re

from inference import InferenceBackend, add_inference_arguments, backend_from_args
from kbs import load_patient, normalize

# Reasoning: much more consistent opinions, but ~40 s per patient instead of 10 s
REASONING = True

SYSTEM_PROMPT = """You are a French clinical pharmacist reviewing the prescription of a patient living with type 2 diabetes.
The case is given in JSON: "contexte" (free text: sex, age, history, symptoms, indication of the treatments),
"constantes_biologie" (free text: vital signs and laboratory values, without reference ranges) and "ordonnance"
(current prescription, lines L1, L2...: drug and strength, then the dosage regimen after the colon).
Knowledge-Based System (KBS) alerts [A1]..., guideline excerpts [R1]... and RCP dosage excerpts [C1]... may follow.

Rules:
- Rely only on the facts of the record and on the provided alerts and excerpts; do not assume missing information.
- You may propose to modify, stop or add a treatment. Only propose stopping a drug for lack of indication if the
  record says so explicitly.
- Without an alert or excerpt to support it, only report an obvious error (dose above the maximum,
  contraindication confirmed by the record).
- An alert never justifies an intervention on its own: weigh its level (CI = contraindication, ASDEC = combination
  not recommended, PE = precaution for use, APEC = to be taken into account) and its recommended action against
  this patient's data. Alerts starting with “Patient à risque” only flag drugs to examine carefully.
- An appropriate prescription must be validated as it is.

Point types:
- "intervention": a confirmed and clinically important problem requires changing the prescription;
- "verification": a problem that would justify an intervention, but missing information is essential to decide;
- "monitoring": acceptable prescription that needs a specific clinical or laboratory monitoring;
- "validation": nothing to report; used alone.

Reply only with a JSON object, written in French except the keys and the "type" values:
{"reasoning": "3 to 6 sentences: key facts of the case, alerts that really apply, problems retained",
 "points": [{"type": "intervention", "text": "Nous proposons ...", "references": ["A1", "R2"], "lines_to_modify": ["L3"]}]}
- 1 to 4 points, most important first. Each "text" has one or two sentences (40 words at most), starts with
  “Nous proposons” or “Nous suggérons” (or “Pas d'intervention proposée”), names the drug and the patient data
  that justify it, and cites no A1, R2 or C1 identifier.
- "references": identifiers of the alerts and excerpts supporting the point; never invent one; empty list if none.
- "lines_to_modify": for an intervention, the lines to modify or stop; otherwise an empty list."""


# Record sent to the LLM: the case text and the prescription lines L1, L2...
def summarize_record(record):
    return {
        "contexte": record["contexte"],
        "constantes_biologie": record["constantes_biologie"],
        "ordonnance": {f"L{number}": line for number, line in enumerate(record["ordonnance"], start=1)},
    }


# A1, R2, C3... identifiers copied into the text despite the prompt (L3 identifiers are kept)
REFERENCE_IN_TEXT_PATTERN = re.compile(r"\s*(?:\([^()]*\b[ARC]\d+\b[^()]*\)|\[[ARC]\d+(?:\s*,\s*[ARC]\d+)*\])")


# From most to least severe
POINT_TYPES = ("intervention", "verification", "monitoring", "validation")


# Accepts variants ("Verification", "PI"...); "verification" if unknown
def point_type(value):
    text = normalize(value).strip()
    if text in ("pi", "ip") or "interv" in text:
        return "intervention"
    for keyword, code in (("verif", "verification"), ("monitor", "monitoring"), ("surveil", "monitoring"),
                          ("valid", "validation")):
        if keyword in text:
            return code
    return "verification"


# Replaces the identifiers cited by the LLM with the matching alerts, excerpts and lines; unknown ones are ignored
def read_response(response, alerts, passages, rcps, line_count):
    references = {f"A{i}": {"type": "alert", "text": alert} for i, alert in enumerate(alerts, start=1)}
    references |= {
        f"R{i}": {"type": "document", "source": p["source"], "page": p["page"]} for i, p in enumerate(passages, start=1)
    }
    references |= {
        f"C{i}": {"type": "rcp", "source": r["source"], "name": r["name"]} for i, r in enumerate(rcps, start=1)
    }
    points = []
    for point in response.get("points") or []:
        if not isinstance(point, dict) or not str(point.get("text", "")).strip():
            continue
        sources = []
        for identifier in point.get("references") or []:
            source = references.get(str(identifier).strip(" []").upper())
            if source and source not in sources:
                sources.append(source)
        type_ = point_type(point.get("type", ""))
        lines = []
        if type_ == "intervention":
            for identifier in point.get("lines_to_modify") or []:
                found = re.fullmatch(r"L(\d+)", str(identifier).strip(" []").upper())
                if found and 1 <= int(found.group(1)) <= line_count and int(found.group(1)) not in lines:
                    lines.append(int(found.group(1)))
        text = REFERENCE_IN_TEXT_PATTERN.sub("", str(point["text"])).strip()
        points.append({"type": type_, "text": text, "sources": sources, "lines_to_modify": lines})
    return points


# The decision is the one of the most severe point, to stay consistent with the points
def analyse_patient(record, passages=(), alerts=(), rcps=(), backend: InferenceBackend | None = None):
    backend = backend if backend is not None else InferenceBackend()
    alerts, passages, rcps = list(alerts), list(passages), list(rcps)
    message = json.dumps(summarize_record(record), ensure_ascii=False, indent=1)
    if alerts:
        message += "\n\nKBS alerts:\n" + "\n".join(f"[A{i}] {alert}" for i, alert in enumerate(alerts, start=1))
    if passages:
        message += "\n\nGuideline excerpts:\n" + "\n\n".join(
            f"[R{i}] ({p['source']}, page {p['page']})\n{p['text']}" for i, p in enumerate(passages, start=1)
        )
    if rcps:
        message += "\n\nRCP excerpts:\n" + "\n\n".join(
            f"[C{i}] ({r['name']})\n{r['text']}" for i, r in enumerate(rcps, start=1)
        )

    response = backend.generate(
        SYSTEM_PROMPT, message,
        max_tokens=12000 if REASONING else 2500,
        reasoning=REASONING,
        json_mode=True,
    )

    response = json.loads(response[response.find("{"):response.rfind("}") + 1])
    points = read_response(response, alerts, passages, rcps, len(record["ordonnance"]))
    if any(point["type"] != "validation" for point in points):
        points = [point for point in points if point["type"] != "validation"]
    most_severe = min((POINT_TYPES.index(point["type"]) for point in points), default=POINT_TYPES.index("validation"))

    return {
        "decision": POINT_TYPES[most_severe],
        "points": points,
        "reasoning": str(response.get("reasoning", "")).strip(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_inference_arguments(parser)
    parser.add_argument("--patient-id", required=True, help="patient_id of the case in cases.json")
    args = parser.parse_args()

    result = analyse_patient(load_patient(args.patient_id), backend=backend_from_args(args))
    print(result["decision"])
    for point in result["points"]:
        print(f"- [{point['type']}] {point['text']}")
