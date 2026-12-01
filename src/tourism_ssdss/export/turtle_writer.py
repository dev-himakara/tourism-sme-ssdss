"""Deterministic Turtle serializer and atomic file writer for TSVO results."""
import os
from pathlib import Path
import tempfile
from typing import Any, Optional, Sequence, Tuple

from tourism_ssdss.export.adapter import EvaluationExportContext, ExportError, build_export_payload
from tourism_ssdss.export.tsvo_graph import (
    DATA_NS,
    DEC_NS,
    RDF_NS,
    RDFS_NS,
    RES_NS,
    TSVO_NS,
    TSVOGraphBuilder,
    XSD_NS,
)

PREFIXES = (
    ("rdf", RDF_NS),
    ("rdfs", RDFS_NS),
    ("xsd", XSD_NS),
    ("tsvo", TSVO_NS),
    ("dec", DEC_NS),
    ("res", RES_NS),
    ("data", DATA_NS),
)


def _compact_term(term: str) -> str:
    if term.startswith("<") and term.endswith(">"):
        uri = term[1:-1]
        for prefix, ns in PREFIXES:
            if uri.startswith(ns):
                local = uri[len(ns):]
                if local and all(c.isalnum() or c in ("_", "-", ".") for c in local) and not local.startswith("."):
                    return f"{prefix}:{local}"
        return term
    # Literal: compact datatype IRI if present
    for prefix, ns in PREFIXES:
        marker = f"^^<{ns}"
        if marker in term and term.endswith(">"):
            val, dt_part = term.split("^^<", 1)
            dt_uri = dt_part[:-1]
            if dt_uri.startswith(ns):
                return f"{val}^^{prefix}:{dt_uri[len(ns):]}"
    return term


def serialize_turtle(triples: Sequence[Tuple[str, str, str]]) -> str:
    """Serialize RDF triples into deterministic Turtle syntax."""
    lines = [f"@prefix {prefix}: <{ns}> ." for prefix, ns in PREFIXES]
    lines.append("")
    for subj, pred, obj in triples:
        s = _compact_term(subj)
        p = "a" if pred == f"<{RDF_NS}type>" else _compact_term(pred)
        o = _compact_term(obj)
        lines.append(f"{s} {p} {o} .")
    lines.append("")
    return "\n".join(lines)


def write_turtle_file(
    turtle_text: str,
    output_path: str | Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Atomically write Turtle text, refusing to overwrite existing files unless overwrite=True."""
    target = Path(output_path)
    if target.exists() and not overwrite:
        raise FileExistsError(
            f"TSVO results file already exists at '{target}'. "
            "Use a distinct run_id or pass overwrite=True to replace it."
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.stem}_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(turtle_text)
        os.replace(tmp_path, target)
        tmp_path = None
        return target
    except Exception as exc:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise ExportError(f"Failed to write TSVO Turtle file '{target}': {exc}") from exc


def export_tsvo_results(
    processing_result: Any,
    output_path: str | Path,
    *,
    context: Optional[EvaluationExportContext] = None,
    overwrite: bool = False,
) -> Path:
    """Convert completed ProcessingResult into a Turtle file at output_path."""
    payload = build_export_payload(processing_result, context=context)
    triples = TSVOGraphBuilder().build(payload)
    turtle_text = serialize_turtle(triples)
    return write_turtle_file(turtle_text, output_path, overwrite=overwrite)
