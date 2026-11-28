# Splits the merged corpus PDF into one PDF per document, named after its summary table.

import re
from pathlib import Path

import pymupdf

CORPUS_PDF = Path("corpus-documentaire.pdf")
OUTPUT_DIR = Path("ressources/rag/RAG_Docs")

# Matches a summary line like "01  HAS 2024 - Strategie therapeutique du DT2\n2–57"
SUMMARY_ENTRY = re.compile(r"^(\d{2})\s+(.+)\n(\d+)[–-](\d+)$", re.MULTILINE)


def read_summary(corpus: pymupdf.Document) -> list[tuple[str, int, int]]:
    summary_text = corpus[0].get_text()
    return [
        (f"{number} {title}", int(first_page), int(last_page))
        for number, title, first_page, last_page in SUMMARY_ENTRY.findall(summary_text)
    ]


def to_filename(name: str) -> str:
    return re.sub(r"\W+", "_", name).strip("_") + ".pdf"


def split_corpus(corpus_pdf: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(corpus_pdf) as corpus:
        for name, first_page, last_page in read_summary(corpus):
            with pymupdf.open() as document:
                # Summary pages are 1-based, pymupdf pages are 0-based
                document.insert_pdf(corpus, from_page=first_page - 1, to_page=last_page - 1)
                document.save(output_dir / to_filename(name), garbage=3, deflate=True)
            print(f"{to_filename(name)} : pages {first_page}–{last_page}")


if __name__ == "__main__":
    split_corpus(CORPUS_PDF, OUTPUT_DIR)
