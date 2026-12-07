"""Deterministic Turtle serializer and atomic file writer for TSVO results."""
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping, Optional, Sequence, Tuple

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
                if local and all(c.isalnum() or c in ("_", "-", ".") for c in local) and not (
                    local.startswith(".") or local.endswith(".")
                ):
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


def _prefix_lines() -> list[str]:
    return [f"@prefix {prefix}: <{ns}> ." for prefix, ns in PREFIXES] + [""]


def _statement(triple: Tuple[str, str, str]) -> str:
    subj, pred, obj = triple
    predicate = "a" if pred == f"<{RDF_NS}type>" else _compact_term(pred)
    return f"{_compact_term(subj)} {predicate} {_compact_term(obj)} ."


def serialize_turtle(triples: Sequence[Tuple[str, str, str]]) -> str:
    """Serialize RDF triples into deterministic Turtle syntax."""
    return "\n".join([*_prefix_lines(), *map(_statement, triples), ""])


def serialize_trig(graphs: Mapping[str, Sequence[Tuple[str, str, str]]]) -> str:
    """Serialize named RDF graphs with one shared set of prefixes."""
    lines = _prefix_lines()
    for graph, triples in graphs.items():
        lines.append(f"{_compact_term(graph)} {{")
        lines.extend(f"    {_statement(triple)}" for triple in triples)
        lines.extend(["}", ""])
    return "\n".join(lines)


def write_rdf_file(
    rdf_text: str,
    output_path: str | Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Write a complete RDF document without exposing a partial file."""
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
            handle.write(rdf_text)
        os.replace(tmp_path, target)
        tmp_path = None
        return target
    except Exception as exc:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise ExportError(f"Failed to write TSVO RDF file '{target}': {exc}") from exc


def write_turtle_file(
    turtle_text: str, output_path: str | Path, *, overwrite: bool = False,
) -> Path:
    """Write a Turtle document atomically."""
    return write_rdf_file(turtle_text, output_path, overwrite=overwrite)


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
