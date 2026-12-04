"""RDF layer: term model, N-Quads canonical form, TriG writer and parser.

The evaluation image has no rdflib, so this module carries its own serialiser and
a TriG/Turtle subset parser. The subset covers exactly what NanoEvidence-Pro
emits (named graphs, prefixed names, literals with datatype or language tag,
``a``, ``;`` and ``,`` separators), plus ``GRAPH`` blocks written by other tools.

Identity: ``ra_code`` implements a *documented* RA-style content address
(SHA-256 over the canonical N-Quads with the artifact code replaced by a single
space, URL-safe Base64, first 43 characters, prefix ``RA``). It is reproducible
by anyone holding the TriG, but it is NOT claimed to be bit-compatible with the
official trustyuri test suite.
"""
from __future__ import annotations

import base64
import hashlib
import re
from typing import Dict, Iterable, List, Tuple

NP_BASE_DEFAULT = "https://w3id.org/nanoevidence/np/"
PLACEHOLDER = " "

PREFIXES: Dict[str, str] = {
    "np": "http://www.nanopub.org/nschema#",
    "prov": "http://www.w3.org/ns/prov#",
    "dct": "http://purl.org/dc/terms/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "npx": "http://purl.org/nanopub/x/",
    "oa": "http://www.w3.org/ns/oa#",
    "nev": "https://w3id.org/nanoevidence/ns#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "owl": "http://www.w3.org/2002/07/owl#",
}

RDF_TYPE = PREFIXES["rdf"] + "type"
XSD_STRING = PREFIXES["xsd"] + "string"
XSD_DOUBLE = PREFIXES["xsd"] + "double"
XSD_INTEGER = PREFIXES["xsd"] + "integer"
XSD_DATETIME = PREFIXES["xsd"] + "dateTime"


class ParseError(ValueError):
    pass


# --------------------------------------------------------------------------- #
# terms
# --------------------------------------------------------------------------- #
def iri(value: str) -> Tuple[str, str]:
    return ("iri", value)


def lit(value: str, datatype: str | None = None, lang: str | None = None) -> Tuple:
    return ("lit", value, datatype, lang)


def _fmt_double(value: float) -> str:
    text = repr(float(value))
    if "e" in text or "E" in text:
        return text
    if "." not in text:
        text += ".0"
    return text


def num(value: float) -> Tuple:
    f = float(value)
    if f.is_integer() and abs(f) < 1e15:
        return lit(str(int(f)), XSD_INTEGER)
    return lit(_fmt_double(f), XSD_DOUBLE)


def is_iri(term) -> bool:
    return isinstance(term, tuple) and term and term[0] == "iri"


def escape_literal(value: str) -> str:
    out = []
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    return "".join(out)


def term_nt(term) -> str:
    if is_iri(term):
        return "<" + term[1] + ">"
    _, value, datatype, lang = term
    body = '"' + escape_literal(value) + '"'
    if lang:
        return body + "@" + lang
    if datatype:
        return body + "^^<" + datatype + ">"
    return body


def qname(value: str) -> str:
    best = None
    for prefix, base in PREFIXES.items():
        if value.startswith(base):
            local = value[len(base):]
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.\-]*", local):
                if best is None or len(base) > len(PREFIXES[best]):
                    best = prefix
    if best is None:
        return "<" + value + ">"
    return best + ":" + value[len(PREFIXES[best]):]


def term_trig(term) -> str:
    if is_iri(term):
        return qname(term[1])
    _, value, datatype, lang = term
    body = '"' + escape_literal(value) + '"'
    if lang:
        return body + "@" + lang
    if datatype:
        if datatype == XSD_INTEGER and re.fullmatch(r"-?\d+", value):
            return value
        if datatype == XSD_DOUBLE and re.fullmatch(r"-?\d+\.\d+([eE][-+]?\d+)?", value):
            return value + "e0"
        return body + "^^" + qname(datatype)
    return body


# --------------------------------------------------------------------------- #
# quads, canonical form, TriG output
# --------------------------------------------------------------------------- #
Quad = Tuple[Tuple, Tuple, Tuple, Tuple]  # graph, subject, predicate, object


def quad(g: str, s: str, p: str, o) -> Quad:
    return (iri(g), iri(s), iri(p), iri(o) if isinstance(o, str) else o)


def canonical_nquads(quads: Iterable[Quad]) -> str:
    lines = []
    for g, s, p, o in quads:
        lines.append(" ".join((term_nt(s), term_nt(p), term_nt(o), term_nt(g))) + " .")
    return "\n".join(sorted(lines))


def ra_code(canonical: str) -> str:
    digest = hashlib.sha256(canonical.encode("utf-8")).digest()
    body = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return "RA" + body[:43]


def trig(quads: List[Quad], prefixes: Dict[str, str] | None = None,
         title: str | None = None) -> str:
    prefixes = dict(PREFIXES if prefixes is None else prefixes)
    out = []
    if title:
        out.append("# " + title.replace("\n", " "))
    for prefix, base in prefixes.items():
        out.append(f"@prefix {prefix}: <{base}> .")
    out.append("")
    order: List[str] = []
    grouped: Dict[str, List[Quad]] = {}
    for q in quads:
        g = q[0][1]
        if g not in grouped:
            grouped[g] = []
            order.append(g)
        grouped[g].append(q)
    for g in order:
        out.append(qname(g) + " {")
        by_subject: Dict[str, List[Quad]] = {}
        subj_order: List[str] = []
        for _, s, p, o in grouped[g]:
            key = term_nt(s)
            if key not in by_subject:
                by_subject[key] = []
                subj_order.append(key)
            by_subject[key].append((s, p, o))
        for key in subj_order:
            rows = by_subject[key]
            subj_txt = term_trig(rows[0][0])
            parts = []
            for s, p, o in rows:
                pred = "a" if p[1] == RDF_TYPE else term_trig(p)
                parts.append(f"{pred} {term_trig(o)}")
            out.append("  " + subj_txt + " " + " ;\n    ".join(parts) + " .")
        out.append("}")
        out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #
_TOKEN = re.compile(
    r"""
    (?P<ws>\s+|\#[^\n]*)
  | (?P<iri><[^>]*>)
  | (?P<lstr>\"\"\"(?:.|\n)*?\"\"\")
  | (?P<str>"(?:[^"\\]|\\.)*")
  | (?P<pname>[A-Za-z][A-Za-z0-9_\-]*:[A-Za-z0-9_\-.%]*)
  | (?P<blank>_:[A-Za-z0-9_\-]+)
  | (?P<kw>@prefix|@base|GRAPH|PREFIX|BASE)
  | (?P<dtmark>\^\^)
  | (?P<lang>@[A-Za-z]+(?:-[A-Za-z0-9]+)*)
  | (?P<num>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)
  | (?P<punct>[.;,{}\[\]()])
  | (?P<word>[A-Za-z][A-Za-z0-9_\-]*)
  | (?P<other>\S)
    """,
    re.VERBOSE,
)


class _Lexer:
    def __init__(self, text: str):
        self.tokens: List[Tuple[str, str, int]] = []
        pos = 0
        while pos < len(text):
            m = _TOKEN.match(text, pos)
            if not m:
                raise ParseError(f"cannot tokenise at offset {pos}")
            kind = m.lastgroup
            value = m.group(0)
            if kind not in ("ws",):
                self.tokens.append((kind, value, pos))
            pos = m.end()
        self.i = 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None, len(self.tokens))

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expect(self, value: str):
        kind, text, pos = self.next()
        if text != value:
            raise ParseError(f"expected '{value}' at offset {pos}, got '{text}'")
        return tok_of(text)

    def at(self, value: str) -> bool:
        return self.peek()[1] == value


def tok_of(text: str):
    return ("punct", text, -1)


def parse_trig(text: str) -> Tuple[List[Quad], Dict[str, str]]:
    if not (text or "").strip():
        raise ParseError("empty document")
    prefixes = dict(PREFIXES)
    lx = _Lexer(text)
    quads: List[Quad] = []
    graph: str | None = None
    while lx.peek()[0] is not None:
        kind, value, pos = lx.peek()
        if kind == "kw" and value in ("@prefix", "PREFIX"):
            lx.next()
            k2, v2, p2 = lx.next()
            if k2 != "pname" or not v2.endswith(":"):
                raise ParseError(f"bad prefix declaration at offset {p2}")
            k3, v3, p3 = lx.next()
            if k3 != "iri":
                raise ParseError(f"bad prefix IRI at offset {p3}")
            prefixes[v2[:-1]] = v3[1:-1]
            lx.next()
            continue
        if kind == "kw" and value in ("@base", "BASE"):
            lx.next(); lx.next(); lx.next()
            continue
        if kind == "kw" and value == "GRAPH":
            lx.next()
            g = _read_iri(lx, prefixes)
            lx.expect("{")
            _parse_graph_body(lx, prefixes, g, quads)
            lx.expect("}")
            continue
        if lx.at("{"):
            lx.next()
            _parse_graph_body(lx, prefixes, graph, quads)
            lx.expect("}")
            continue
        # either "graph { ... }" or a default-graph statement
        nxt = lx.tokens[lx.i + 1] if lx.i + 1 < len(lx.tokens) else (None, None, -1)
        if nxt[1] == "{":
            g = _read_iri(lx, prefixes)
            lx.expect("{")
            _parse_graph_body(lx, prefixes, g, quads)
            lx.expect("}")
            continue
        _parse_statement(lx, prefixes, graph, quads)
    return quads, prefixes


def _read_iri(lx: _Lexer, prefixes: Dict[str, str]) -> str:
    kind, value, pos = lx.next()
    if kind == "iri":
        return value[1:-1]
    if kind == "pname":
        prefix, _, local = value.partition(":")
        if prefix not in prefixes:
            raise ParseError(f"unknown prefix '{prefix}' at offset {pos}")
        return prefixes[prefix] + local
    raise ParseError(f"expected IRI at offset {pos}, got '{value}'")


def _read_term(lx: _Lexer, prefixes: Dict[str, str]):
    kind, value, pos = lx.next()
    if kind == "iri":
        return iri(value[1:-1])
    if kind == "pname":
        return iri(_read_iri_from(kind, value, pos, prefixes))
    if kind in ("str", "lstr"):
        body = value[3:-3] if kind == "lstr" else value[1:-1]
        body = _unescape(body)
        datatype = None
        lang = None
        if lx.at("^^"):
            lx.next()
            datatype = _read_iri(lx, prefixes)
        elif lx.peek()[0] == "lang":
            lang = lx.next()[1][1:]
        return lit(body, datatype, lang)
    if kind == "num":
        if "." in value or "e" in value.lower():
            return lit(_fmt_double(float(value)), XSD_DOUBLE)
        return lit(str(int(value)), XSD_INTEGER)
    if kind == "word" and value in ("true", "false"):
        return lit(value, PREFIXES["xsd"] + "boolean")
    if kind == "blank":
        return iri("urn:blank:" + value[2:])
    raise ParseError(f"unexpected term '{value}' at offset {pos}")


def _read_iri_from(kind, value, pos, prefixes) -> str:
    prefix, _, local = value.partition(":")
    if prefix not in prefixes:
        raise ParseError(f"unknown prefix '{prefix}' at offset {pos}")
    return prefixes[prefix] + local


def _unescape(body: str) -> str:
    out = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
            if nxt in mapping:
                out.append(mapping[nxt]); i += 2; continue
            out.append(nxt); i += 2; continue
        out.append(ch)
        i += 1
    return "".join(out)


def _is_subject_start(lx: _Lexer) -> bool:
    kind, value, _ = lx.peek()
    return kind in ("iri", "pname", "blank") or value == "[" or (kind == "word" and value == "a")


def _parse_graph_body(lx: _Lexer, prefixes, graph, quads: List[Quad]) -> None:
    while lx.peek()[0] is not None and not lx.at("}"):
        _parse_statement(lx, prefixes, graph, quads)


def _parse_statement(lx: _Lexer, prefixes, graph, quads: List[Quad]) -> None:
    subject = _read_term(lx, prefixes)
    while True:
        kind, value, pos = lx.peek()
        if value == "a":
            lx.next()
            predicate = iri(RDF_TYPE)
        else:
            predicate = _read_term(lx, prefixes)
        while True:
            obj = _read_term(lx, prefixes)
            quads.append((iri(graph) if graph else iri(""), subject, predicate, obj))
            if lx.at(","):
                lx.next()
                continue
            break
        if lx.at(";"):
            lx.next()
            if lx.at(".") or lx.at("}"):
                break
            continue
        break
    if lx.at("."):
        lx.next()
    elif not lx.at("}") and lx.peek()[0] is not None:
        kind, value, pos = lx.peek()
        raise ParseError(f"expected '.' at offset {pos}, got '{value}'")


def count_graphs(quads: List[Quad]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for g, _s, _p, _o in quads:
        out[g[1]] = out.get(g[1], 0) + 1
    return out
