"""Segmenter, definition and reference rules on small hand-written texts (edge cases)."""

from __future__ import annotations

import time

from financial_docs_copilot.domain.corpus import (
    AnomalyReason,
    ParsedDocument,
    ParsedPage,
    ProvisionKind,
    TextSource,
)
from financial_docs_copilot.services.ingestion.pipeline import (
    StructuredVersion,
    link_references,
    structure_document,
)


def _structure(*pages: str) -> StructuredVersion:
    doc = ParsedDocument(
        pages=tuple(
            ParsedPage(number=i, text=t, source=TextSource.TEXT_LAYER, quality=1.0)
            for i, t in enumerate(pages, start=1)
        ),
        parser_name="test",
        parser_version="0",
        media_type="text/plain",
    )
    return structure_document(doc, version_id="t@1", instrument_id="t")


def _paths(sv: StructuredVersion) -> list[str]:
    return [p.path for p in sv.provisions]


def test_wrapped_reference_is_not_a_marker() -> None:
    sv = _structure(
        "1. (1) A bank shall keep records.\n"
        "(2) A bank shall apply the requirements of paragraph\n"
        "(a) of subsection (1) to owners."
    )
    assert _paths(sv) == ["s.1", "s.1 > (1)", "s.1 > (2)"]


def test_wrapped_first_line_is_text_and_the_marginal_heading_wins() -> None:
    sv = _structure(
        "Interpretation\n"
        "1. In this Directive, \u201ccustomer\u201d means a person who holds an account with a\n"
        "bank.\n"
        "CUSTOMER DUE DILIGENCE\n"
        "2. A bank shall verify identity."
    )
    first = sv.provisions[0]
    assert (first.path, first.heading) == ("s.1", "Interpretation")
    assert "\u201ccustomer\u201d means" in first.text


def test_unwrapped_run_in_heading_is_still_a_heading() -> None:
    sv = _structure("1. CITATION\n1.1 This Directive may be cited as the Test Directive.")
    assert sv.provisions[0].heading == "CITATION"


def test_out_of_sequence_number_stays_in_text_and_is_reported() -> None:
    sv = _structure(
        "1. First rule.\n2. Second rule, which lasts\n2024. and continues here.\n3. Third."
    )
    assert _paths(sv) == ["s.1", "s.2", "s.3"]
    s2 = sv.by_path("s.2")
    assert s2 is not None and "2024. and continues here." in s2.text
    assert [a.reason for a in sv.anomalies] == [AnomalyReason.OUT_OF_SEQUENCE_MARKER]


def test_small_section_gaps_are_accepted_but_reported() -> None:
    sv = _structure("1. First.\n4. Fourth (2 and 3 repealed).")
    assert _paths(sv) == ["s.1", "s.4"]
    assert [a.reason for a in sv.anomalies] == [AnomalyReason.NUMBERING_GAP]


def test_letter_i_after_h_versus_roman_i_under_a_letter() -> None:
    letters = "\n".join(f"({c}) item {c};" for c in "abcdefgh")
    sv = _structure(
        f"1. (1) A list\n{letters}\n(i) item i, being\n(i) first; or\n(ii) second;\n(j) item j."
    )
    kinds = {p.path: p.kind for p in sv.provisions}
    assert kinds["s.1 > (1)(i)"] is ProvisionKind.PARAGRAPH
    assert kinds["s.1 > (1)(i)(i)"] is ProvisionKind.SUBPARAGRAPH
    assert kinds["s.1 > (1)(i)(ii)"] is ProvisionKind.SUBPARAGRAPH
    assert kinds["s.1 > (1)(j)"] is ProvisionKind.PARAGRAPH


def test_roman_list_directly_under_a_subsection() -> None:
    sv = _structure("1. (1) Either\n(i) this; or\n(ii) that.\n(2) Next.")
    assert _paths(sv) == ["s.1", "s.1 > (1)", "s.1 > (1)(i)", "s.1 > (1)(ii)", "s.1 > (2)"]


def test_decimal_clauses_need_their_parent() -> None:
    sv = _structure(
        "1. SCOPE\n1.1 Applies.\n1.1.1 Detail.\n1.2 More.\n2. NEXT\n2.1 Rule.\n3.4 Stray number."
    )
    assert _paths(sv) == ["s.1", "s.1 > 1.1", "s.1 > 1.1 > 1.1.1", "s.1 > 1.2", "s.2", "s.2 > 2.1"]
    assert [a.reason for a in sv.anomalies] == [AnomalyReason.OUT_OF_SEQUENCE_MARKER]


def test_part_title_versus_section_marginal_heading() -> None:
    sv = _structure(
        "PART I\nShort title\n1. This Act may be cited.\n"
        "PART II - POWERS\nPowers\n2. The Bank may act."
    )
    parts = {p.path: p.heading for p in sv.provisions}
    assert parts == {
        "Part I": None,
        "Part I > s.1": "Short title",
        "Part II": "POWERS",
        "Part II > s.2": "Powers",
    }


def test_text_after_a_full_stop_line_is_a_heading_only_if_heading_like() -> None:
    sv = _structure("1. A bank shall act.\nthe customer is protected\n2. Next rule.")
    s2 = sv.by_path("s.2")
    assert s2 is not None and s2.heading is None
    s1 = sv.by_path("s.1")
    assert s1 is not None and s1.text.endswith("the customer is protected")


def test_document_without_markers_is_all_flagged() -> None:
    sv = _structure("A memo with no numbered provisions.\nJust prose.")
    assert sv.provisions == ()
    (span,) = sv.flagged
    assert (span.char_start, span.char_end) == (0, len(sv.canonical.text))


def test_page_numbers_and_running_dashes_are_removed() -> None:
    sv = _structure("12\n1. Rule one\ncontinues.\n- 1 -", "2\n2. Rule two.\nPage 2 of 2")
    assert sv.canonical.text == "1. Rule one\ncontinues.\n2. Rule two."
    assert sv.canonical.furniture_removed == (2, 2)
    s2 = sv.by_path("s.2")
    assert s2 is not None and (s2.page_start, s2.page_end) == (2, 2)


def test_unicode_is_normalised_and_invisible_characters_dropped() -> None:
    nbsp, soft_hyphen, zero_width = "\N{NO-BREAK SPACE}", "\N{SOFT HYPHEN}", "\N{ZERO WIDTH SPACE}"
    sv = _structure(f"1.{nbsp}A{soft_hyphen}bank{zero_width} shall act.")
    assert sv.canonical.text == "1. Abank shall act."


def test_hostile_input_is_bounded() -> None:
    """INV-03: long lines of marker-like noise must not blow up the regexes."""
    noise = "(" * 5000 + "1" * 5000 + " section " * 2000 + "“" * 3000 + " means"
    start = time.perf_counter()
    sv = _structure("1. Start.\n" + noise + "\n" + "(a) " * 3000)
    link_references(sv, {}, lambda _i, _h: None)
    assert time.perf_counter() - start < 2.0


def test_definition_scoped_to_a_part() -> None:
    sv = _structure(
        'PART I\nGENERAL\n1. In this Part, "officer" means an officer of the Bank.\n'
        "PART II\nOTHER\n2. Rule."
    )
    (definition,) = sv.definitions
    part_one = sv.by_path("Part I")
    assert part_one is not None and definition.scope_provision_id == part_one.id


def test_reference_to_unknown_named_instrument_is_external() -> None:
    sv = _structure("1. As required by section 5 of the Payment Systems Act, 2019 (Act 987).")
    (ref,) = link_references(sv, {}, lambda _i, _h: None)
    assert ref.target_instrument_id is None and ref.external_instrument_ref == "Act 987"
    assert ref.target_version_hint == "2019" and not ref.resolved


def test_known_alias_by_act_number() -> None:
    sv = _structure("1. As required by section 5 of the Banking Act, 2016 (Act 930).")
    (ref,) = link_references(
        sv, {"Act 930": "gh-act-930"}, lambda i, h: {"s.5": "P5"} if i == "gh-act-930" else None
    )
    assert (ref.target_instrument_id, ref.to_provision_id) == ("gh-act-930", "P5")


def test_section_list_and_subsection_of_section() -> None:
    sv = _structure(
        "1. A bank that breaches sections 2, 3 and 4 or subsection (2) of section 3 is liable.\n"
        "2. A.\n3. (1) B.\n(2) C.\n4. D."
    )
    refs = link_references(sv, {}, lambda _i, _h: None)
    assert sorted(r.target_ref for r in refs) == ["s.2", "s.3", "s.3 > (2)", "s.4"]
    assert all(r.resolved for r in refs)
