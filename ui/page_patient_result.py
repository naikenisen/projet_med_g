# Clinical case opened from the list: the case on top, the model output and its sources below.

import html

import streamlit as st

from rcp import read_dosage
from ui.common import case_id, label
from ui.page_rag_documents import open_document

# Decision of generation.py: most severe point type
DECISION_LABELS = {
    "intervention": "INTERVENTION PROPOSÉE",
    "verification": "VÉRIFICATION PROPOSÉE",
    "monitoring": "SURVEILLANCE PROPOSÉE",
    "validation": "PRESCRIPTION VALIDÉE",
}
STATUS_LABELS = {
    "intervention": "Intervention proposée",
    "verification": "Vérification proposée",
    "monitoring": "Surveillance proposée",
    "validation": "Validé",
    "error": "Erreur d'analyse",
    "not_analysed": "Non analysé",
}


# records: list browsed by the previous / next buttons
def render_page(records, results):
    patient_id = st.session_state.open_patient
    position = next(i for i, r in enumerate(records) if case_id(r) == patient_id)
    result = results.get(patient_id)
    _navigation_bar(records, position, result)
    _case_frame(records[position], result)
    _output_frame(result, patient_id)


def open_patient(patient_id):
    st.session_state.open_patient = patient_id


def close_patient():
    st.session_state.open_patient = None


# (code, label) of a case status
def status(result):
    if result is None:
        code = "not_analysed"
    elif "error" in result:
        code = "error"
    else:
        code = result["decision"]
    return code, STATUS_LABELS[code]


def _navigation_bar(records, position, result):
    code, state_label = status(result)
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


# Lines the model proposes to modify are shown in red
def _case_frame(record, result):
    to_modify = {n for point in (result or {}).get("points", []) for n in point.get("lines_to_modify", [])}
    lines = "".join(
        f'<li class="{"to-modify" if number in to_modify else ""}"><b>L{number}</b> {html.escape(line)}</li>'
        for number, line in enumerate(record["ordonnance"], start=1)
    )
    with st.container(border=True):
        label("Cas clinique")
        st.markdown(
            f'<p class="case-field"><b>Contexte :</b> {html.escape(record["contexte"])}</p>'
            f'<p class="case-field"><b>Constantes et biologie :</b> {html.escape(record["constantes_biologie"])}</p>'
            f'<p class="case-field"><b>Ordonnance :</b></p><ul class="prescription">{lines}</ul>',
            unsafe_allow_html=True,
        )


def _output_frame(result, patient_id):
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

        code = result["decision"]
        st.markdown(f'<div class="decision {code}">{DECISION_LABELS[code]}</div>', unsafe_allow_html=True)
        for number, point in enumerate(result["points"]):
            _point(point, key=f"point-{patient_id}-{number}")
        if result.get("reasoning"):
            with st.expander("Raisonnement du modèle"):
                st.write(result["reasoning"])
        st.markdown(f'<div class="muted">Analysé le {result["date"]}</div>', unsafe_allow_html=True)


# Opinion point in a frame (CSS st-key-frame-<type>), followed by its sources
def _point(point, key):
    with st.container(key=f"frame-{point['type']}-{key}"):
        st.markdown(f'<p class="point {point["type"]}">{html.escape(point["text"])}</p>', unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            st.markdown('<span class="sources-title">Sources</span>', unsafe_allow_html=True)
            if not point["sources"]:
                st.markdown('<span class="llm-source">connaissances du modèle uniquement</span>',
                            unsafe_allow_html=True)
            for number, source in enumerate(point["sources"]):
                _source_button(source, key=f"{key}-{number}")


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
