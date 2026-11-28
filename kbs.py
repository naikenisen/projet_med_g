# Knowledge-Based System (KBS) on the CLIPS inference engine: the prescription becomes facts and the rules of the .clp files raise the alerts.

import argparse
import functools
import json
import os
import re
import tempfile
import unicodedata

import clips

PROJECT_FOLDER = os.path.dirname(os.path.abspath(__file__))
CASES_FILE = os.path.join(PROJECT_FOLDER, "cases.json")
KBS_FOLDER = os.path.join(PROJECT_FOLDER, "ressources", "kbs")
# Generic rule
BASE_FILE = os.path.join(KBS_FOLDER, "base.clp")
# ANSM Thesaurus and DDI-Predictor interactions
GENERIC_RULES_FILE = os.path.join(KBS_FOLDER, "generic_rules.clp")
# Hospital-specific rules, written by the LLM
PERSONALIZED_RULES_FILE = os.path.join(KBS_FOLDER, "personalized_rules.clp")

# Common names of the prescriptions -> name used by the Thesaurus
DRUG_SYNONYMS = {"aspirine": "acetylsalicylique"}


def read_file(path):
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as file:
        return file.read()


# Lowercase without accents: "Paracétamol" == "PARACETAMOL"
def normalize(text):
    text = unicodedata.normalize("NFD", str(text).lower())
    return "".join(c for c in text if not unicodedata.combining(c))


# "Metformine 1 000 mg : 1 cp matin et soir" -> "Metformine 1 000 mg" (the dosage regimen is left out)
def drug_label(line):
    return line.split(":", 1)[0].strip()


# All word sequences of the label, so a rule finds "glargine" in "Insuline glargine U100"
def word_sequences(label):
    label = normalize(label)
    words = list(re.finditer(r"\w+", label))
    return {label[first.start():last.end()] for i, first in enumerate(words) for last in words[i:]}


# "Metformine 1 000 mg : 1 cp matin et soir" -> "METFORMINE"
def drug_name(line):
    return re.split(r"[\d,(:]", line, maxsplit=1)[0].strip().upper()


# Translates the prescription into facts (templates described in base.clp)
def assert_prescription(env, record):
    for line, prescription in enumerate(record["ordonnance"]):
        label = drug_label(prescription)
        env.find_template("treatment").assert_fact(line=line, label=label, name=drug_name(prescription))
        drugs = word_sequences(label)
        drugs |= {DRUG_SYNONYMS[words] for words in drugs if words in DRUG_SYNONYMS}
        for words in drugs:
            env.find_template("prescribed").assert_fact(line=line, drug=words)


# CLIPS environment with base.clp, then the rules given as text
# CLIPS only loads files, so the text goes through a temporary file
def create_environment(rules=""):
    env = clips.Environment()
    env.load(BASE_FILE)
    if rules:
        with tempfile.NamedTemporaryFile("w", suffix=".clp", encoding="utf-8", delete=False) as file:
            file.write(rules)
        try:
            env.load(file.name)
        finally:
            os.remove(file.name)
    return env


# Cached because generic_rules.clp is slow to load; cleared when the personalized rules change
@functools.lru_cache(maxsize=None)
def kbs_environment():
    env = create_environment(read_file(PERSONALIZED_RULES_FILE))
    env.load(GENERIC_RULES_FILE)
    return env


# Alerts of the record, one per message, followed by the prescription lines involved
def apply_rules(record, env):
    env.reset()
    assert_prescription(env, record)
    env.run()

    lines = record["ordonnance"]
    alerts = {}
    for fact in env.facts():
        if fact.template.name != "alert":
            continue
        message = str(fact["message"])
        if message not in alerts:
            involved = " ; ".join(lines[line] for line in fact["lines"])
            alerts[message] = f"{message} [Prescription: {involved}]" if involved else message
    return list(alerts.values())


def check_rules(record):
    return apply_rules(record, kbs_environment())


def load_cases(path=CASES_FILE):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def load_patient(patient_id, path=CASES_FILE):
    for record in load_cases(path):
        if str(record["patient_id"]) == str(patient_id):
            return record
    raise SystemExit(f"Patient not found: {patient_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--patient-id", required=True, help="patient_id of the case in cases.json")
    args = parser.parse_args()

    alerts = check_rules(load_patient(args.patient_id))
    if alerts:
        for alert in alerts:
            print(alert)
    else:
        print("No alert")
