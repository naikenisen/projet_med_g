# Finds the ANSM RCP (summary of product characteristics) of each prescribed drug and reads its dosage section.

import argparse
import functools
import os
import re

from kbs import drug_label, load_patient, normalize

# Each file holds a front matter then only the section 4.2 (Posologie et mode d'administration)
RCP_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ressources", "rag", "RCP")


def words(text):
    return re.findall(r"[a-z0-9]+", normalize(text))


# Words of each file name without its CIS code: "62782120_irbesartan_arrow_150_mg_comprime.md"
@functools.lru_cache(maxsize=None)
def rcp_index():
    if not os.path.isdir(RCP_FOLDER):
        return []
    return [(set(words(name.split("_", 1)[1][:-3])), name) for name in os.listdir(RCP_FOLDER) if name.endswith(".md")]


# "Metformine 1 000 mg : 1 cp matin et soir" -> "60001234_metformine_biogaran_1000_mg_comprime.md"
def find_rcp(line):
    label = drug_label(line)
    drug = re.split(r"[\d,(]", label, maxsplit=1)[0]
    # First word of each active ingredient: the salt ("METFORMINE CHLORHYDRATE") is not in the file names
    ingredients = {words(part)[0] for part in drug.split("+") if words(part)}
    found = re.search(r"\(([^)]*)\)", label)
    brand = set(words(found.group(1))) if found else set()
    # "(LABO ARROW)" names a laboratory, not a brand: it only separates the candidates
    is_laboratory = "labo" in brand
    numbers = set(re.findall(r"\d+", label.split(",")[0]))

    candidates = [(tokens, name) for tokens, name in rcp_index()
                  if (ingredients and ingredients <= tokens) or (brand and not is_laboratory and brand <= tokens)]
    if not candidates:
        return None
    label_words = set(words(drug)) | brand | numbers
    # The brand names the exact product (KARDEGIC 75 mg, not an aspirin 500 mg): it comes first
    has_brand = lambda tokens: bool(brand) and not is_laboratory and brand <= tokens
    return max(candidates, key=lambda c: (has_brand(c[0]), len(label_words & c[0]), -len(c[1])))[1]


# (denomination, dosage section) of an RCP file
def read_dosage(file_name):
    # basename prevents leaving the folder with a name like "../../file.md"
    with open(os.path.join(RCP_FOLDER, os.path.basename(file_name)), encoding="utf-8") as file:
        text = file.read()
    denomination = re.search(r'^denomination: "?(.*?)"?$', text, re.M)
    dosage = text.split("\n---\n", 1)[-1].strip()
    return (denomination.group(1) if denomination else file_name), dosage


# One excerpt per RCP of the prescription: {"source": file name, "name": denomination, "text": dosage section}
def rcp_excerpts(record):
    file_names = []
    for line in record["ordonnance"]:
        file_name = find_rcp(line)
        if file_name and file_name not in file_names:
            file_names.append(file_name)
    excerpts = []
    for file_name in file_names:
        name, text = read_dosage(file_name)
        if text:
            excerpts.append({"source": file_name, "name": name, "text": text})
    return excerpts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--patient-id", required=True, help="patient_id of the case in cases.json")
    args = parser.parse_args()

    for line in load_patient(args.patient_id)["ordonnance"]:
        print(f"{line} -> {find_rcp(line)}")
