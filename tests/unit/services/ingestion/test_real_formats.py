"""Layouts found in the real corpus (M2 slice 3), reproduced on small invented texts.

Each test names the real-world pattern it covers. The texts are fictional, so these tests
check the rules, not accuracy on any real instrument (INV-17).
"""

from __future__ import annotations

from financial_docs_copilot.domain.corpus import (
    AnomalyReason,
    FlagReason,
    ParsedDocument,
    ParsedPage,
    ProvisionKind,
    TextSource,
)
from financial_docs_copilot.services.ingestion.canonical import build_canonical_text
from financial_docs_copilot.services.ingestion.pipeline import (
    StructuredVersion,
    structure_document,
)
from financial_docs_copilot.services.ingestion.segmenter import caps_heading, contents_lines


def _doc(*pages: str) -> ParsedDocument:
    return ParsedDocument(
        pages=tuple(
            ParsedPage(number=i, text=t, source=TextSource.TEXT_LAYER, quality=1.0)
            for i, t in enumerate(pages, start=1)
        ),
        parser_name="test",
        parser_version="0",
        media_type="text/plain",
    )


def _structure(*pages: str) -> StructuredVersion:
    return structure_document(_doc(*pages), version_id="t@1", instrument_id="t")


def _paths(sv: StructuredVersion) -> list[str]:
    return [p.path for p in sv.provisions]


# ───────────────────────────── page furniture ─────────────────────────────


def test_running_headers_and_page_numbers_are_removed_from_page_edges() -> None:
    # Act style: alternating two-line running headers plus a bare page number.
    odd, even = "Act 9 Examplia Deposit-Taking", "Examplia Deposit-Taking Act 9"
    pages = [
        f"{odd if n % 2 else even}\nInstitutions Act, 2020\n{n}\n{n}. A bank shall act {n}."
        for n in range(1, 7)
    ]
    c = build_canonical_text(_doc(*pages))
    assert "Institutions Act" not in c.text and "Deposit-Taking" not in c.text
    assert c.text.split("\n") == [f"{n}. A bank shall act {n}." for n in range(1, 7)]


def test_marking_lines_and_roman_page_numbers_are_removed() -> None:
    pages = [f"Page | {r}\nPUBLIC\nPUBLIC\nBody line {r}.\n" for r in ("i", "ii", "iii", "iv")]
    c = build_canonical_text(_doc(*pages))
    assert c.text.split("\n") == [
        "Body line i.",
        "Body line ii.",
        "Body line iii.",
        "Body line iv.",
    ]


def test_repeated_body_lines_are_kept() -> None:
    # The same sentence in the middle of every page isn't an edge line, so it stays.
    pages = [
        f"Top {n}\na {n}\nb {n}\nc {n}\nA bank shall comply.\nd {n}\ne {n}\nend {n}"
        for n in range(4)
    ]
    c = build_canonical_text(_doc(*pages))
    assert c.text.count("A bank shall comply.") == 4


def test_running_lines_need_several_pages() -> None:
    # Two short pages that share a first line: not enough evidence of a running header.
    c = build_canonical_text(_doc("EXAMPLIA ACT\n1. One.", "EXAMPLIA ACT\n2. Two."))
    assert c.text.count("EXAMPLIA ACT") == 2


# ───────────────────────────── contents tables ─────────────────────────────


def test_arrangement_of_sections_is_front_matter_not_sections() -> None:
    sv = _structure(
        "EXAMPLIA DEPOSIT ACT\n"
        "ARRANGEMENT OF SECTIONS\n"
        "Section\n"
        "1. Application of this Act\n"
        "2. Licensing authority\n"
        "3. Requirement of a licence\n"
        "AN ACT to regulate deposit-taking.\n"
        "Application of this Act\n"
        "1. (1) This Act applies to banks.\n"
        "(2) It does not apply to the Central Bank.\n"
        "2. The Central Bank is the licensing authority.\n"
        "3. A person shall not take deposits without a licence."
    )
    assert _paths(sv) == ["s.1", "s.1 > (1)", "s.1 > (2)", "s.2", "s.3"]
    assert not sv.anomalies
    assert sv.flagged[0].reason is FlagReason.FRONT_MATTER
    front = sv.canonical.text[: sv.flagged[0].char_end]
    assert "2. Licensing authority" in front


def test_dotted_contents_table_is_skipped() -> None:
    sv = _structure(
        "TABLE OF CONTENTS\n"
        "1.0. PREAMBLE ............................ 4\n"
        "2.0. APPLICABILITY ....................... 4\n"
        "3.0. EFFECTIVE DATE ...................... 5\n"
        "1.0. PREAMBLE\n"
        "This Guideline is issued under the Act.\n"
        "2.0.APPLICABILITY\n"
        "It applies to agents.\n"
        "3.0. EFFECTIVE DATE\n"
        "It takes effect on issue."
    )
    assert _paths(sv) == ["s.1", "s.2", "s.3"]
    assert [p.heading for p in sv.provisions] == ["PREAMBLE", "APPLICABILITY", "EFFECTIVE DATE"]
    assert [p.label for p in sv.provisions] == ["1.0.", "2.0.", "3.0."]
    assert not sv.anomalies


def test_contents_entries_without_leaders_need_a_run_of_three() -> None:
    lines = [
        "PART I - PRELIMINARY 1",
        "1. Objective 1",
        "2. Applicability 2",
        "body text that ends in a number 12",
        "1. A bank shall act within 30",
    ]
    found = contents_lines(lines, page_count=40)
    assert found == frozenset({0, 1, 2})


def test_a_lone_contents_word_in_the_body_removes_nothing() -> None:
    sv = _structure(
        "1. A report has these parts.\nCONTENTS\n2. The report lists its contents.\n3. Done."
    )
    assert _paths(sv) == ["s.1", "s.2", "s.3"]


# ───────────────────────────── guideline numbering ─────────────────────────────


def test_decimal_sections_with_restarting_lists() -> None:
    sv = _structure(
        "1.0 PURPOSE\n"
        "This Note explains identity checks.\n"
        "2.0 ONBOARDING\n"
        "1. Institutions shall use the national card.\n"
        "2. Institutions shall also:\n"
        "a. verify the photograph; and\n"
        "b. record the card number, where:\n"
        "i. the card is valid; or\n"
        "ii. a renewal is pending.\n"
        "3.0 EXISTING CUSTOMERS\n"
        "1. Institutions shall update records.\n"
        "3.1 Timelines\n"
        "3.1.1. Updates are due within a year."
    )
    assert _paths(sv) == [
        "s.1",
        "s.2",
        "s.2 > (1)",
        "s.2 > (2)",
        "s.2 > (2)(a)",
        "s.2 > (2)(b)",
        "s.2 > (2)(b)(i)",
        "s.2 > (2)(b)(ii)",
        "s.3",
        "s.3 > (1)",
        "s.3 > 3.1",
        "s.3 > 3.1 > 3.1.1",
    ]
    labels = {p.path: p.label for p in sv.provisions}
    assert labels["s.2 > (2)(a)"] == "a." and labels["s.2 > (2)(b)(i)"] == "i."
    assert not sv.anomalies


def test_caps_heading_sections_with_restarting_lists() -> None:
    sv = _structure(
        "PART I - GOVERNANCE\n"
        "1. THE BOARD\n"
        "The Board shall:\n"
        "1. approve the security strategy;\n"
        "2. receive quarterly reports;\n"
        "3. review incidents.\n"
        "2. SENIOR MANAGEMENT\n"
        "1. Senior Management shall allocate resources.\n"
        "2. Senior Management shall report to the Board."
    )
    assert _paths(sv) == [
        "Part I",
        "Part I > s.1",
        "Part I > s.1 > (1)",
        "Part I > s.1 > (2)",
        "Part I > s.1 > (3)",
        "Part I > s.2",
        "Part I > s.2 > (1)",
        "Part I > s.2 > (2)",
    ]
    assert not sv.anomalies


def test_part_heading_inside_a_list_does_not_turn_items_into_sections() -> None:
    # The PDF's text order puts the next Part's heading before the end of a list.
    sv = _structure(
        "PART I - GOVERNANCE\n"
        "1. THE BOARD\n"
        "1. The Board approves the strategy.\n"
        "2. THE MANAGEMENT\n"
        "1. Management allocates resources.\n"
        "2. Management reports to the Board.\n"
        "PART II - AUDIT\n"
        "3. Management reviews incidents.\n"
        "3. INTERNAL AUDITS\n"
        "1. An independent unit audits security."
    )
    sections = [p.path for p in sv.provisions if p.kind is ProvisionKind.SECTION]
    assert sections == ["Part I > s.1", "Part I > s.2", "Part II > s.3"]
    part_two = sv.by_path("Part II")
    assert part_two is not None and "3. Management reviews incidents." in part_two.text
    assert [a.reason for a in sv.anomalies] == [AnomalyReason.OUT_OF_SEQUENCE_MARKER]


def test_dotted_letters_do_not_match_abbreviations() -> None:
    sv = _structure("1. (1) A bank shall keep records,\ne.g. ledgers.\n(2) A bank shall report.")
    assert _paths(sv) == ["s.1", "s.1 > (1)", "s.1 > (2)"]


def test_caps_heading() -> None:
    assert caps_heading("APPLICABILITY")
    assert caps_heading("RFIs WITH INTERNATIONAL AFFILIATION")
    assert not caps_heading("Application of this Act")
    assert not caps_heading("THE BOARD SHALL APPROVE.")
    assert not caps_heading("A")


# ───────────────────────────── schedules ─────────────────────────────


def test_schedules_restart_section_numbering() -> None:
    sv = _structure(
        "1. A bank shall hold capital.\n"
        "2. A bank shall report.\n"
        "Annexure A \u2013 Capital Framework\n"
        "1. Tier one capital.\n"
        "2. Tier two capital.\n"
        "Annexure B \u2013 Reporting Forms\n"
        "1. Form one."
    )
    assert _paths(sv) == [
        "s.1",
        "s.2",
        "Annexure A",
        "Annexure A > s.1",
        "Annexure A > s.2",
        "Annexure B",
        "Annexure B > s.1",
    ]
    annex = sv.by_path("Annexure A")
    assert annex is not None and annex.kind is ProvisionKind.SCHEDULE
    assert annex.heading == "Capital Framework" and annex.parent_id is None


def test_schedule_after_a_reference_word_is_still_a_schedule() -> None:
    sv = _structure(
        "1. A bank shall comply in full with the paragraph\n"
        "ANNEXURE A - PROPORTIONALITY\n"
        "1. Tier one banks comply in full."
    )
    assert _paths(sv) == ["s.1", "Annexure A", "Annexure A > s.1"]


def test_ordinal_schedules_and_repeated_schedule_headers() -> None:
    sv = _structure(
        "1. Fees are set out in the First Schedule.\n"
        "FIRST SCHEDULE\n"
        "1. Licence fee.\n"
        "FIRST SCHEDULE\n"  # repeated as a page header: text, no anomaly
        "2. Renewal fee.\n"
        "SECOND SCHEDULE\n"
        "1. Penalties."
    )
    assert _paths(sv) == [
        "s.1",
        "Schedule 1",
        "Schedule 1 > s.1",
        "Schedule 1 > s.2",
        "Schedule 2",
        "Schedule 2 > s.1",
    ]
    assert not sv.anomalies


def test_schedule_mentioned_in_prose_is_not_a_marker() -> None:
    sv = _structure("1. The forms are in\nAnnexure A of this Directive.\n2. Done.")
    assert _paths(sv) == ["s.1", "s.2"]


def test_ocr_arrangement_with_lost_first_entries_is_still_skipped() -> None:
    # A two-column contents table read by OCR: numbers apart from titles, "1."-"4." garbled.
    sv = _structure(
        "EXAMPLIA AML ACT\n"
        "ARRANGEMENT OF SECTIONS\n"
        "Section\n"
        "MW PB WN Re\n"
        ". Money laundering\n"
        "5.\n"
        "6.\n"
        "7.\n"
        "Penalty for money laundering\n"
        "AN ACT to prohibit money laundering.\n"
        "1. (1) A person shall not launder money.\n"
        "(2) A person who does commits an offence.\n"
        "2. The Centre is established.",
        # The body is much longer than the contents table, as in a real Act.
        "\n".join(f"{n}. The Centre shall do duty {n}." for n in range(3, 40)),
    )
    sections = [p.path for p in sv.provisions if p.kind is ProvisionKind.SECTION]
    assert sections == [f"s.{n}" for n in range(1, 40)]
    assert not sv.anomalies


def test_arrangement_fallback_needs_marker_lines_in_between() -> None:
    # A heading followed directly by the body: nothing is treated as a contents table.
    sv = _structure("ARRANGEMENT OF SECTIONS\nSection\n1. A bank shall act.\n2. It reports.")
    assert _paths(sv) == ["s.1", "s.2"]
