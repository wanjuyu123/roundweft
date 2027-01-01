"""Literal text in the offline report must stay literal."""
import unittest

from roundweft.basic_report import _statement_side_html


class StatementRenderingTests(unittest.TestCase):
    def test_escape_before_adding_line_breaks(self):
        side = {"text": "<b>H1</b> & H2\nnext", "path": "notes/<i>.md", "version": "<v>"}
        rendered = _statement_side_html(side)
        self.assertIn("&lt;b&gt;H1&lt;/b&gt; &amp; H2<br>next", rendered)
        self.assertIn("&lt;i&gt;.md", rendered)
        self.assertIn("&lt;v&gt;", rendered)
        self.assertNotIn("<b>H1", rendered)
