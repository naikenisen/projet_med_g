# Reviews a patient's prescription with the LLM: corrected prescription and critical analysis.

import argparse
import json
import re

from inference import InferenceBackend, add_inference_arguments, backend_from_args
from kbs import load_patient

# Reasoning: much more consistent answers, but ~40 s per patient instead of 10 s
REASONING = True

SYSTEM_PROMPT = """You are a French general practitioner reviewing the prescription of your patient living with type 2 diabetes.
The case is given in JSON: "contexte" (free text: sex, age, history, symptoms, indication of the treatments),
"constantes_biologie" (free text: vital signs and laboratory values, without reference ranges) and "ordonnance"
(current prescription, lines L1, L2...: drug and strength, then the dosage regimen after the colon).
Knowledge-Based System (KBS) alerts [A1]..., guideline excerpts [R1]... and RCP dosage excerpts [C1]... may follow.

Write the corrected prescription and its critical analysis:
- Rely on the facts of the case and on the provided alerts and excerpts; do not assume missing information.
- You may keep, modify, stop or add treatments. Only stop a drug for lack of indication if the case says so
  explicitly.
- A KBS alert does not justify a change on its own: weigh its level (CI = contraindication, ASDEC = combination not
  recommended, PE = precaution for use, APEC = to be taken into account) and its recommended action against this
  patient's data.
- An appropriate prescription must be kept unchanged: never change a treatment without a clear benefit for this
  patient.

Reply only with a JSON object, written in French:
{"ordonnance_apres": ["Metformine 1 000 mg : 1 cp matin et soir", "..."], "analyse_critique": "..."}
- "ordonnance_apres": the full prescription after your review, one line per drug, in the same format as the input
  ("drug strength : dosage regimen"). Copy the unchanged lines exactly and leave out the stopped drugs.
- "analyse_critique": 3 to 8 sentences: the problems found and the changes made (or why nothing is changed), the
  points of caution and the monitoring. Cite the alerts and excerpts used with their identifier in brackets right
  after the sentence they support, e.g. [R2] or [A1, C1]; say when a point relies only on your own knowledge.
  Never invent an identifier."""


# Record sent to the LLM: the case text and the prescription lines L1, L2...
def summarize_record(record):
    return {
        "contexte": record["contexte"],
        "constantes_biologie": record["constantes_biologie"],
        "ordonnance": {f"L{number}": line for number, line in enumerate(record["ordonnance"], start=1)},
    }


# Citations of the LLM: [R2] or [A1, C1]
CITATION_PATTERN = re.compile(r"\[\s*([ARC]\d+(?:\s*[,;]\s*[ARC]\d+)*)\s*\]")


# {identifier: source} of the alerts, guideline excerpts and RCP excerpts sent to the LLM
def source_by_identifier(alerts, passages, rcps):
    sources = {f"A{i}": {"type": "alert", "text": alert} for i, alert in enumerate(alerts, start=1)}
    sources |= {f"R{i}": {"type": "document", "source": p["source"], "page": p["page"]}
                for i, p in enumerate(passages, start=1)}
    sources |= {f"C{i}": {"type": "rcp", "source": r["source"], "name": r["name"]} for i, r in enumerate(rcps, start=1)}
    return sources


# Readable reference, so that the analysis can be read without the identifiers
def source_label(source):
    if source["type"] == "alert":
        # "Interaction A + B (level) : message" -> "KBS : Interaction A + B (level)"
        return "KBS : " + source["text"].split(" : ", 1)[0]
    if source["type"] == "rcp":
        return "RCP " + source["name"]
    return f"{source['source']}, p. {source['page']}"


# Replaces the cited identifiers with readable references; unknown identifiers are removed
# Returns the analysis and the cited sources, in citation order
def resolve_citations(analysis, sources_by_identifier):
    cited = []

    def replace(match):
        sources = [sources_by_identifier[i] for i in re.findall(r"[ARC]\d+", match.group(1)) if i in sources_by_identifier]
        cited.extend(source for source in sources if source not in cited)
        return " [" + " ; ".join(source_label(source) for source in sources) + "]" if sources else ""

    text = CITATION_PATTERN.sub(replace, analysis)
    # Spaces left before a dot or a comma by a removed citation
    return re.sub(r"\s+([.,])", r"\1", re.sub(r" +\[", " [", text)).strip(), cited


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
    analysis, sources = resolve_citations(str(response.get("analyse_critique", "")),
                                          source_by_identifier(alerts, passages, rcps))
    return {
        "ordonnance_apres": [str(line).strip() for line in response.get("ordonnance_apres") or [] if str(line).strip()],
        "analyse_critique": analysis,
        "sources": sources,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_inference_arguments(parser)
    parser.add_argument("--patient-id", required=True, help="patient_id of the case in cases.json")
    args = parser.parse_args()

    result = analyse_patient(load_patient(args.patient_id), backend=backend_from_args(args))
    print("Ordonnance après :")
    for line in result["ordonnance_apres"]:
        print(f"- {line}")
    print(f"\nAnalyse critique :\n{result['analyse_critique']}")
