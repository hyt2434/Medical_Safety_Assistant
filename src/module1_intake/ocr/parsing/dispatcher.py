"""Route OCR evidence to supported document layouts."""
from module1_intake.ocr.parsing.columns import extract_column_table
from module1_intake.ocr.parsing.legacy import find_numbered_row_starters, split_product, extract_legacy_prescription
from module1_intake.ocr.parsing.receipt import extract_receipt
from module1_intake.ocr.parsing.strength_table import extract_strength_table
from module1_intake.ocr.parsing.tables import extract_quantity_table
from module1_intake.ocr.parsing.numbered import extract_numbered_prescription
from module1_intake.ocr.parsing.headerless import extract_headerless
from module1_intake.ocr.parsing.usage_list import extract_usage_list
from module1_intake.ocr.parsing.rows import extract_row_anchored


def extract_printed_prescription(raw):
    """Known templates first, then generic fallbacks.

    A template parser that raises ValueError recognised its layout but could
    not verify it (for example a table without its count footer). The column
    parser may read it when no row is missing. The generic row parser may read
    it only when the list is closed by an explicit footer, so no boundary is
    guessed; otherwise the template error is kept.
    """
    words = raw.get('words') or []
    for parser in (extract_receipt, extract_strength_table, extract_quantity_table,
                   extract_numbered_prescription, extract_headerless):
        try:
            result = parser(words)
        except ValueError:
            result = extract_column_table(words) or extract_row_anchored(words, require_end=True)
            if result is None:
                raise
        if result is not None:
            return result
    try:
        return extract_legacy_prescription(words)
    except ValueError:
        for parser in (extract_column_table, extract_row_anchored, extract_usage_list):
            result = parser(words)
            if result is not None:
                return result
        raise
