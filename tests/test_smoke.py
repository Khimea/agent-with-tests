from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_docs_corpus_has_six_documents_and_manifest():
    corpus = ROOT / "docs_corpus"
    assert len(list(corpus.glob("*.md"))) == 6
    assert (corpus / "manifest.json").is_file()


def test_pinned_dependencies_import():
    import llm_eval  # noqa: F401
    import opentelemetry.sdk.trace  # noqa: F401
    import rag_eval.retrievers  # noqa: F401
