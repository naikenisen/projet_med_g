# "Résultats d'analyse" page: analysis launch and list of the day's cases.

import html
from dataclasses import dataclass, field

import streamlit as st

import main
from kbs import load_cases
from ui import page_patient_result
from ui.common import case_id
from ui.page_patient_result import open_patient, status


def render_page():
    state = build_state()
    st.session_state.setdefault("open_patient", None)

    shown = filtered_patients(state)
    patient_id = st.session_state.open_patient
    if patient_id in state.statuses:
        records = shown if any(case_id(r) == patient_id for r in shown) else state.sorted_patients
        page_patient_result.render_page(records, state.results)
    else:
        st.session_state.open_patient = None
        _render_overview(state)
        _render_filters()
        _render_list(state, shown)


# Records needing an action come first
STATUS_ORDER = {"modified": 0, "error": 1, "not_analysed": 2, "unchanged": 3}


# Page state, rebuilt from the files on every run
@dataclass
class ResultsState:
    patients: list
    # {patient id: analysis result}
    results: dict = field(default_factory=dict)
    # {patient id: status code}
    statuses: dict = field(default_factory=dict)
    # Records needing an action come first
    sorted_patients: list = field(default_factory=list)

    # Records never analysed or in error
    @property
    def to_analyse(self):
        return [r for r in self.patients if self.statuses[case_id(r)] in ("not_analysed", "error")]


def build_state():
    patients = load_cases()
    results = main.load_results()
    statuses = {case_id(r): status(r, results.get(case_id(r)))[0] for r in patients}
    sorted_patients = sorted(patients, key=lambda r: STATUS_ORDER[statuses[case_id(r)]])
    return ResultsState(patients, results, statuses, sorted_patients)


def _render_overview(state):
    title_column, action_column = st.columns([3, 1], vertical_alignment="center")
    title_column.markdown(
        '<p class="page-title">Analyse des prescriptions</p>'
        '<p class="page-subtitle">Médecin généraliste assisté par un Knowledge-Based System (KBS), des référentiels et un modèle de langage</p>',
        unsafe_allow_html=True,
    )
    run = action_column.button(
        f"Lancer l'analyse ({len(state.to_analyse)} dossiers)" if state.to_analyse
        else "Tous les patients ont été analysés",
        type="primary",
        disabled=not state.to_analyse,
        use_container_width=True,
        help="Analyse uniquement les dossiers non analysés ou en erreur",
    )

    if run:
        _run_analysis(state)


def _run_analysis(state):
    total = len(state.to_analyse)
    bar = st.progress(0.0, text="Analyse en cours...")
    try:
        for number, patient_id in enumerate(main.analyse_cases(backend=st.session_state.backend), start=1):
            bar.progress(min(number / total, 1.0), text=f"Dossier {patient_id} analysé ({number}/{total})")
    except Exception as error:
        bar.empty()
        st.error(f"Échec de main.py : {error}")
        return
    bar.empty()
    st.rerun()


# Filter code: (label, statuses shown; None = all)
FILTERS = {
    "all": ("Tous", None),
    "modified": ("Modifiées", {"modified"}),
    "unchanged": ("Inchangées", {"unchanged"}),
    "others": ("Non analysés / erreurs", {"not_analysed", "error"}),
}


# Records matching the filter and the search (id or prescription line)
def filtered_patients(state):
    selected_filter = st.session_state.get("filter", "all")
    search = st.session_state.get("search", "").strip().lower()
    return [
        r for r in state.sorted_patients
        if (FILTERS[selected_filter][1] is None or state.statuses[case_id(r)] in FILTERS[selected_filter][1])
        and (
            not search
            or search in case_id(r)
            or any(search in line.lower() for line in r["ordonnance"])
        )
    ]


def _render_filters():
    filter_column, search_column = st.columns([3, 1], vertical_alignment="bottom")
    filter_column.radio("Filtre", list(FILTERS), format_func=lambda code: FILTERS[code][0], horizontal=True,
                        label_visibility="collapsed", key="filter")
    search_column.text_input("Recherche", placeholder="Numéro du cas ou médicament",
                             label_visibility="collapsed", key="search")


# Scrollable area (CSS .st-key-patient-list), one clickable row per patient
def _render_list(state, shown):
    if not shown:
        st.caption("Aucun dossier ne correspond à la sélection.")
        return

    with st.container(key="patient-list", gap=None):
        st.markdown(
            '<div class="patient-row header-row"><span>Cas</span><span>Statut</span>'
            '<span>Lignes de traitement</span><span>Alertes</span><span>Analysé le</span></div>',
            unsafe_allow_html=True,
        )
        for record in shown:
            _patient_row(state, record)


# HTML row covered by an invisible button that opens the record
def _patient_row(state, record):
    patient_id = case_id(record)
    result = state.results.get(patient_id) or {}
    code, state_label = status(record, state.results.get(patient_id))
    cells = [
        f"<b>{html.escape(patient_id)}</b>",
        f'<span class="status {code}">{html.escape(state_label)}</span>',
        str(len(record["ordonnance"])),
        str(len(result.get("alerts", []))) if result.get("alerts") else "—",
        html.escape(result.get("date", "")) or "—",
    ]
    with st.container(key=f"row-{patient_id}", gap=None):
        st.markdown('<div class="patient-row">' + "".join(f"<span>{c}</span>" for c in cells) + "</div>",
                    unsafe_allow_html=True)
        st.button(f"Ouvrir le cas {patient_id}", key=f"open-{patient_id}", on_click=open_patient,
                  args=(patient_id,), use_container_width=True)

