# Clinical case opened from the list: the case on top, then the model output (with its score) next to the ground truth.

import html
import json
import os

import streamlit as st

from kbs import PROJECT_FOLDER
from rcp import read_dosage
from ui.common import case_id, label
from ui.page_rag_documents import open_document

GROUND_TRUTH_FILE = os.path.join(PROJECT_FOLDER, "ground_truth.json")
# Doctor's answers: score of each analysis out of 10, e.g. {"10": 7}
VALIDATION_FILE = os.path.join(PROJECT_FOLDER, "validation.json")

STATUS_LABELS = {
    "modified": "Ordonnance modifiée",
    "unchanged": "Ordonnance inchangée",
    "error": "Erreur d'analyse",
    "not_analysed": "Non analysé",
}


# records: list browsed by the previous / next buttons
def render_page(records, results):
    patient_id = st.session_state.open_patient
    position = next(i for i, r in enumerate(records) if case_id(r) == patient_id)
    record, result = records[position], results.get(patient_id)
    _navigation_bar(records, position, result)
    _case_frame(record, result)
    model_column, truth_column = st.columns(2, gap="medium")
    with model_column:
        _output_frame(record, result)
    with truth_column:
        _ground_truth_frame(record)


def open_patient(patient_id):
    st.session_state.open_patient = patient_id


def close_patient():
    st.session_state.open_patient = None


# (code, label) of a case status
def status(record, result):
    if result is None:
        code = "not_analysed"
    elif "error" in result:
        code = "error"
    else:
        code = "unchanged" if result["ordonnance_apres"] == record["ordonnance"] else "modified"
    return code, STATUS_LABELS[code]


def _navigation_bar(records, position, result):
    code, state_label = status(records[position], result)
    back_column, title_column, previous_column, position_column, next_column = st.columns(
        [1.3, 4.6, 1, 0.7, 1], vertical_alignment="center"
    )
    back_column.button("← Liste des cas", on_click=close_patient, use_container_width=True)
    title_column.markdown(
        f'<span class="page-title">Cas {html.escape(case_id(records[position]))}</span> &nbsp; '
        f'<span class="status {code}">{html.escape(state_label)}</span>',
        unsafe_allow_html=True,
    )
    if position > 0:
        previous_column.button("‹ Précédent", on_click=open_patient, args=(case_id(records[position - 1]),),
                               use_container_width=True)
    position_column.markdown(f'<div class="muted" style="text-align:center; margin:0">{position + 1} / {len(records)}</div>',
                             unsafe_allow_html=True)
    if position < len(records) - 1:
        next_column.button("Suivant ›", on_click=open_patient, args=(case_id(records[position + 1]),),
                           use_container_width=True)


# Prescription as an HTML list; the highlighted lines get css_class
def prescription_list(lines, highlighted, css_class):
    items = "".join(
        f'<li class="{css_class if line in highlighted else ""}">{html.escape(line)}</li>' for line in lines
    )
    return f'<ul class="prescription">{items}</ul>'


# Lines missing from the prescription after review are struck through in red
def _case_frame(record, result):
    after = (result or {}).get("ordonnance_apres", record["ordonnance"])
    removed = [line for line in record["ordonnance"] if line not in after]
    with st.container(border=True):
        label("Cas clinique")
        st.markdown(
            f'<p class="case-field"><b>Contexte :</b> {html.escape(record["contexte"])}</p>'
            f'<p class="case-field"><b>Constantes et biologie :</b> {html.escape(record["constantes_biologie"])}</p>'
            f'<p class="case-field"><b>Ordonnance :</b></p>'
            + prescription_list(record["ordonnance"], removed, "removed"),
            unsafe_allow_html=True,
        )


# New or modified lines of the prescription after review are in green
def _output_frame(record, result):
    with st.container(border=True):
        label("Sortie du modèle")
        if result is None:
            st.info("Cas non analysé.")
            return
        if "error" in result:
            st.markdown(f'<div class="decision error">Échec de l’analyse ({result["date"]})</div>',
                        unsafe_allow_html=True)
            st.code(result["error"], language=None)
            return

        added = [line for line in result["ordonnance_apres"] if line not in record["ordonnance"]]
        st.markdown(
            '<p class="case-field"><b>Ordonnance après révision :</b></p>'
            + prescription_list(result["ordonnance_apres"], added, "added")
            + f'<p class="case-field"><b>Analyse critique :</b> {html.escape(result["analyse_critique"])}</p>',
            unsafe_allow_html=True,
        )
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            st.markdown('<span class="sources-title">Sources</span>', unsafe_allow_html=True)
            if not result["sources"]:
                st.markdown('<span class="llm-source">connaissances du modèle uniquement</span>',
                            unsafe_allow_html=True)
            for number, source in enumerate(result["sources"]):
                _source_button(source, key=f"source-{case_id(record)}-{number}")
        st.markdown(f'<div class="muted">Analysé le {result["date"]}</div>', unsafe_allow_html=True)
        _score(case_id(record))


def read_json(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as file:
        return json.load(file)


# Selecting the same score again unselects it and removes the score
def save_score(patient_id):
    scores = read_json(VALIDATION_FILE)
    score = st.session_state[f"score-{patient_id}"]
    if score is None:
        scores.pop(patient_id, None)
    else:
        scores[patient_id] = score
    with open(VALIDATION_FILE, "w", encoding="utf-8") as file:
        json.dump(scores, file, ensure_ascii=False, indent=2)


def _score(patient_id):
    st.segmented_control(
        "Qualité de l'analyse (sur 10)", list(range(11)), default=read_json(VALIDATION_FILE).get(patient_id),
        key=f"score-{patient_id}", on_change=save_score, args=(patient_id,),
    )


# Expected answer of ground_truth.json; lines added or modified compared with the case are in green
def _ground_truth_frame(record):
    truths = {str(truth["patient_id"]): truth for truth in read_json(GROUND_TRUTH_FILE)}
    truth = truths.get(case_id(record))
    with st.container(border=True):
        label("Vérité terrain")
        if truth is None:
            st.info("Pas de vérité terrain pour ce cas.")
            return
        added = [line for line in truth["ordonnance_apres"] if line not in record["ordonnance"]]
        st.markdown(
            '<p class="case-field"><b>Ordonnance après révision :</b></p>'
            + prescription_list(truth["ordonnance_apres"], added, "added")
            + f'<p class="case-field"><b>Références :</b> {html.escape(truth["references_disponibles"])}</p>'
            + f'<p class="case-field"><b>Analyse critique :</b> {html.escape(truth["analyse_critique"])}</p>'
            + f'<p class="case-field"><b>Action avant validation :</b> {html.escape(truth["action_avant_validation"])}</p>',
            unsafe_allow_html=True,
        )


def _source_button(source, key):
    if source["type"] == "alert":
        if st.button("Alerte KBS", key=key, type="tertiary", help=source["text"]):
            _open_alert(source["text"])
    elif source["type"] == "rcp":
        if st.button(f"RCP : {source['name']}", key=key, type="tertiary"):
            _open_rcp(source["source"])
    elif st.button(f"{source['source']}, p. {source['page']}", key=key, type="tertiary"):
        open_document(source["source"], source["page"])


@st.dialog("Alerte du KBS", width="large")
def _open_alert(alert):
    st.write(alert)


@st.dialog("Résumé des caractéristiques du produit (ANSM)", width="large")
def _open_rcp(file_name):
    name, text = read_dosage(file_name)
    st.markdown(f"**{name}**")
    st.markdown(text)
