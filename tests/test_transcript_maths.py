# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Maths in the HTML transcript is MathML, so a screen reader reads it as maths, not as dollar signs."""
from slidemage import transcript


def _html(markdown: str) -> str:
    return transcript.markdown_to_html_body(markdown)


def test_dollar_maths_becomes_inline_mathml_without_dollars():
    html = _html(r"The energy is $E = mc^2$ here.")
    assert "<math " in html and 'display="inline"' in html
    assert "$" not in html
    assert "<msup><mi>c</mi><mn>2</mn></msup>" in html


def test_double_dollar_and_brackets_become_display_mathml():
    assert 'display="block"' in _html(r"$$\sqrt{x}$$")
    assert 'display="block"' in _html(r"\[\sqrt{x}\]")
    assert "\\[" not in _html(r"\[\sqrt{x}\]")
    assert "<msqrt>" in _html(r"\(\sqrt{x}\)")


def test_paren_delimiters_become_inline_mathml():
    html = _html(r"a \(\sqrt{x}\) b")
    assert 'display="inline"' in html and "\\(" not in html


def test_currency_dollars_are_not_maths():
    assert _html("costs $5 and $10") == "<p>costs $5 and $10</p>"


def test_dollars_inside_code_spans_are_left_alone():
    html = _html("code `$HOME` and $x$")
    assert "<code>$HOME</code>" in html
    assert html.count("<math ") == 1


def test_a_formula_the_converter_rejects_keeps_its_latex_text(monkeypatch):
    def refuse(tex, display):
        raise ValueError("no")

    monkeypatch.setattr(transcript, "convert", refuse)
    assert _html(r"x $a<b$ y") == "<p>x <span>a&lt;b</span> y</p>"
