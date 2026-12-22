"""A UPI id that OCR splits around the '@' ("geeta.1 @okicici") is read as one id (sakshya_trail.ocr._joined_at)."""

from sakshya_trail.ocr import analyse
from tests.test_ocr_rules import lines


def test_a_space_before_the_at_sign_does_not_lose_the_upi_id():
    r = analyse(lines("Send the money to this UPI ID", "geeta.1 @okicici", "Name: GEETA", "10:02 AM"))
    assert r["kind"] == "chat_instruction"
    assert r["fields"]["payee"]["value"] == "geeta.1@okicici"


def test_spaces_on_both_sides_of_the_at_sign_are_joined_too():
    r = analyse(lines("Transfer to", "geeta.1@ okicici"))
    assert r["kind"] == "chat_instruction" and r["fields"]["payee"]["value"] == "geeta.1@okicici"


def test_an_email_style_line_without_spaces_is_unchanged():
    r = analyse(lines("Paid to", "holder1@okaxis", "UPI Transaction ID", "435100000001"))
    assert r["fields"]["payee"]["value"] == "holder1@okaxis"
