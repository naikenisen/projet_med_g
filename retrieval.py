# Searches ChromaDB for the guideline passages useful to analyse a patient.

import argparse
import json

from generation import summarize_record
from indexing import get_collection
from inference import InferenceBackend, add_inference_arguments, backend_from_args
from kbs import drug_label, load_patient

RESULTS_PER_QUERY = 3
MAX_PASSAGES = 8
# Extra passages found from the LLM context, added after the main ones
MAX_LLM_PASSAGES = 4

# Prefix recommended by Qwen3-Embedding, for queries only
INSTRUCTION = "Instruct: Retrieve the medical guidelines useful to analyse this prescription\nQuery: "

LLM_CONTEXT_PROMPT = """You are a French general practitioner. You are given the case of a patient living with type 2
diabetes in JSON. Write up to 8 short sentences to search the guidelines: the patient's notable conditions, the
targets to check (HbA1c, blood pressure, LDL), the likely indication of the notable treatments and the drug
combinations to check. Describe the situation, do not judge the prescription.
Write each sentence in French, then its English translation on the next line. One sentence per line, without
numbering or bullet points."""


# One query per prescription line, without its dosage regimen
def build_queries(record):
    queries = []
    for line in record["ordonnance"]:
        query = drug_label(line)
        if query not in queries:
            queries.append(query)
    return queries


# Short context sentences written by the LLM from the patient record, used as extra queries
def llm_context(record, backend: InferenceBackend | None = None):
    backend = backend if backend is not None else InferenceBackend()
    text = backend.generate(
        LLM_CONTEXT_PROMPT, json.dumps(summarize_record(record), ensure_ascii=False),
        max_tokens=1000,
    )
    return [line.strip(" -•*") for line in text.splitlines() if line.strip(" -•*")]


# Passages closest to the queries, without duplicates, sorted by distance
def search(queries, backend: InferenceBackend | None = None):
    if not queries:
        return []
    backend = backend if backend is not None else InferenceBackend()
    collection = get_collection(backend=backend)
    vectors = backend.embed([INSTRUCTION + q for q in queries])

    results = collection.query(query_embeddings=vectors, n_results=RESULTS_PER_QUERY)

    passages = {}
    for i in range(len(queries)):
        for passage_id, text, meta, distance in zip(
            results["ids"][i], results["documents"][i], results["metadatas"][i], results["distances"][i]
        ):
            if passage_id not in passages or distance < passages[passage_id]["distance"]:
                passages[passage_id] = {"text": text, "source": meta["source"], "page": meta["page"], "distance": distance}
    return sorted(passages.values(), key=lambda p: p["distance"])


# Passages from the code queries first, then the new passages found from the LLM context
def retrieve_context(record, backend: InferenceBackend | None = None):
    backend = backend if backend is not None else InferenceBackend()
    passages = search(build_queries(record), backend=backend)[:MAX_PASSAGES]
    known_texts = [p["text"] for p in passages]
    llm_passages = [
        p for p in search(llm_context(record, backend=backend), backend=backend) if p["text"] not in known_texts
    ]
    return passages + llm_passages[:MAX_LLM_PASSAGES]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_inference_arguments(parser)
    parser.add_argument("--patient-id", required=True, help="patient_id of the case in cases.json")
    args = parser.parse_args()

    for p in retrieve_context(load_patient(args.patient_id), backend=backend_from_args(args)):
        print(f"[{p['source']}, page {p['page']}]\n{p['text']}\n")
