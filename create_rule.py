# Drafts a personalized CLIPS rule with the LLM from a pharmacist request, checks it and saves it in personalized_rules.clp.

import argparse
import json
import os
import re

import clips

from inference import InferenceBackend, add_inference_arguments, backend_from_args
from kbs import BASE_FILE, PERSONALIZED_RULES_FILE, create_environment, kbs_environment, read_file

# CLIPS functions forbidden in personalized rules: file and system access
FORBIDDEN_FUNCTIONS = ("system", "open", "remove", "rename", "load", "batch", "save", "bsave", "bload", "eval", "build", "exit")


def rule_names(rule):
    return re.findall(r"\(defrule\s+([^\s()]+)", rule)


# Without empty lines, so a rule stays a single block of the file
def compact(rule):
    return "\n".join(line.rstrip() for line in rule.strip().splitlines() if line.strip())


def load_personalized_rules():
    return [block.strip() for block in read_file(PERSONALIZED_RULES_FILE).split("\n\n") if block.strip()]


# Empty list if the rule (CLIPS text) is safe and loads in CLIPS
def rule_errors(rule):
    if not rule_names(rule):
        return ["the rule must contain at least one defrule"]
    forbidden = re.findall(r"\((" + "|".join(FORBIDDEN_FUNCTIONS) + r")[\s)*]", rule)
    if forbidden:
        return [f"forbidden CLIPS function: {forbidden[0]}"]
    taken = set(rule_names(rule)) & set(rule_names(read_file(BASE_FILE)))
    if taken:
        return ["names already used in base.clp: " + ", ".join(sorted(taken))]
    try:
        create_environment(rule)
    except clips.CLIPSError as error:
        return [str(error)]
    return []


# Saves only if all the rules are valid; returns the list of errors
def save_personalized_rules(rules):
    errors = []
    names = []
    for number, rule in enumerate(rules, start=1):
        errors += [f"Rule {number}: {e}" for e in rule_errors(rule)]
        names += rule_names(rule)
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        errors.append("names used by several rules: " + ", ".join(duplicates))
    if not errors:
        with open(PERSONALIZED_RULES_FILE, "w", encoding="utf-8") as file:
            file.write("\n\n".join(compact(rule) for rule in rules) + "\n")
        kbs_environment.cache_clear()
    return errors


def add_personalized_rule(rule):
    return save_personalized_rules(load_personalized_rules() + [rule])


RULE_PROMPT = """You are a clinical pharmacist and a CLIPS expert. Translate the pharmacist's request into a CLIPS rule
for the Knowledge-Based System (KBS) that analyses prescriptions.
Reply only with a JSON object: {"clips": "<CLIPS code>"}, or {"error": "short explanation"} if the request
cannot be expressed with the facts below. The KBS only knows the drugs: no patient data, no dosage regimen.

Facts:
- (treatment (line <n>) (label <string>) (name <string>)): prescription line, e.g. label "Metformine 1 000 mg",
  name "METFORMINE".
- (prescribed (line <n>) (drug <string>)): drug of a line, as a lowercase French INN without accents. Equivalent
  drugs: (drug "ibuprofene" | "ketoprofene"). Two drugs on distinct lines: (line ?l1) then (line ?l2&~?l1).
Raise an alert with (assert (alert (message "<problem and action, in French>") (lines <line variables>))).

Format: first line "; <short title in French>", then one or more defrule sharing a name prefix specific to this
rule. No empty line, no deftemplate, no deffunction; intermediate results are ordered facts.

Example:
; Ramipril + spironolactone : risque d'hyperkaliémie
(defrule ramipril-spironolactone
  (prescribed (line ?l1) (drug "ramipril"))
  (prescribed (line ?l2&~?l1) (drug "spironolactone"))
  =>
  (assert (alert (message "Interaction ramipril + spironolactone : risque d'hyperkaliémie, surveiller la kaliémie") (lines ?l1 ?l2))))"""


# Translates the request into a validated CLIPS rule, without saving it; ValueError if impossible
def propose_rule(request, backend: InferenceBackend | None = None):
    backend = backend if backend is not None else InferenceBackend()
    response = backend.generate(
        RULE_PROMPT, request,
        max_tokens=2048,
        json_mode=True,
    )
    response = json.loads(response[response.find("{"):response.rfind("}") + 1])
    if "error" in response:
        raise ValueError(response["error"])

    rule = compact(str(response.get("clips", "")))
    errors = rule_errors(rule)
    if errors:
        raise ValueError("invalid proposed rule: " + " ; ".join(errors))
    return rule


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_inference_arguments(parser)
    parser.add_argument("--request", required=True, help="natural-language request: the LLM drafts a personalized rule")
    args = parser.parse_args()

    rule = propose_rule(args.request, backend=backend_from_args(args))
    print(rule)
    if input(f"Save this rule to {os.path.relpath(PERSONALIZED_RULES_FILE)}? [y/N] ").strip().lower() == "y":
        errors = add_personalized_rule(rule)
        print("\n".join(errors) if errors else "Rule saved.")
