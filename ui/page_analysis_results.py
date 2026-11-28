# "Résultats d'analyse" page: indicators, analysis launch and patient list.

import html
from dataclasses import dataclass, field

import streamlit as st

import main
from kbs import load_cases
from ui import page_patient_result
from ui.common import case_id
from ui.page_patient_result import STATUS_LABELS, open_patient, status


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
        _render_filters(state)
        _render_list(state, shown)


# Records needing an action come first
STATUS_ORDER = {"intervention": 0, "verification": 1, "monitoring": 2, "error": 3, "not_analysed": 4, "validation": 5}


# Page state, rebuilt from the files on every run
@dataclass
class ResultsState:
    patients: list
    # {patient id: analysis result}
    results: dict = field(default_factory=dict)
    # {patient id: status code}
    statuses: dict = field(default_factory=dict)
    # {status code: number of records}
    counts: dict = field(default_factory=dict)
    # Records needing an action come first
    sorted_patients: list = field(default_factory=list)

    # Records never analysed or in error
    @property
    def to_analyse(self):
        return [r for r in self.patients if self.statuses[case_id(r)] in ("not_analysed", "error")]


def build_state():
    patients = load_cases()
    results = main.load_results()
    statuses = {case_id(r): status(results.get(case_id(r)))[0] for r in patients}
    counts = {code: list(statuses.values()).count(code) for code in STATUS_LABELS}
    sorted_patients = sorted(patients, key=lambda r: STATUS_ORDER[statuses[case_id(r)]])
    return ResultsState(patients, results, statuses, counts, sorted_patients)


def _render_overview(state):
    title_column, action_column = st.columns([3, 1], vertical_alignment="center")
    title_column.markdown(
        '<p class="page-title">Analyse des prescriptions</p>'
        '<p class="page-subtitle">Knowledge-Based System (KBS), référentiels et modèle de langage</p>',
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
    _indicators(state)

    if run:
        _run_analysis(state)


def _indicators(state):
    counts = state.counts
    st.markdown(
        f"""
    <div class="indicators">
      <div class="indicator"><div class="value">{len(state.patients)}</div><div class="name">Dossiers</div></div>
      <div class="indicator"><div class="value">{len(state.patients) - counts["not_analysed"]}</div><div class="name">Analysés</div></div>
      <div class="indicator orange"><div class="value">{counts["intervention"]}</div><div class="name">Interventions</div></div>
      <div class="indicator purple"><div class="value">{counts["verification"]}</div><div class="name">Vérifications</div></div>
      <div class="indicator blue"><div class="value">{counts["monitoring"]}</div><div class="name">Surveillances</div></div>
      <div class="indicator green"><div class="value">{counts["validation"]}</div><div class="name">Validés</div></div>
      <div class="indicator red"><div class="value">{counts["error"]}</div><div class="name">Erreurs</div></div>
      <div class="indicator"><div class="value">{counts["not_analysed"]}</div><div class="name">Non analysés</div></div>
    </div>
    """,
        unsafe_allow_html=True,
    )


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
    "intervention": ("Interventions", {"intervention"}),
    "verification": ("Vérifications", {"verification"}),
    "monitoring": ("Surveillances", {"monitoring"}),
    "validation": ("Validés", {"validation"}),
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


def _render_filters(state):
    def filter_label(code):
        name, codes = FILTERS[code]
        return name if codes is None else f"{name} ({sum(state.counts[c] for c in codes)})"

    filter_column, search_column = st.columns([3, 1], vertical_alignment="bottom")
    filter_column.radio("Filtre", list(FILTERS), format_func=filter_label, horizontal=True,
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
    code, state_label = status(state.results.get(patient_id))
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

