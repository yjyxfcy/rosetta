"""Regression tests for the SystemVerilog always-block lift gate.

`always @(posedge)` -> `always_ff` and `always @*` -> `always_comb` are only
semantics-preserving when the Verilog block was already a legal
always_ff/always_comb.  These cases are the shapes where a mechanical keyword
swap produces an artifact that violates IEEE 1800 (a timing control in the body,
or a variable another process also writes); the adapter must keep their legal
Verilog spelling and explain why.
"""
import unittest

from compat_layer.adapters.eda import EdaVerilogAdapter


class AlwaysLiftSafetyTests(unittest.TestCase):
    def setUp(self):
        self.adapter = EdaVerilogAdapter()

    def deliver(self, source: str):
        result = self.adapter.old_to_new(source)
        self.assertTrue(result.success, result.errors)
        return result

    def assert_kept(self, result, *fragments: str):
        self.assertNotIn("always_ff", result.content)
        self.assertNotIn("always_comb", result.content)
        self.assertIn("always @(", result.content)
        joined = " ".join(result.warnings)
        for fragment in fragments:
            self.assertIn(fragment, joined)

    def test_braceless_if_else_body_hides_a_second_writer(self):
        # The body is one if/else statement, so the write to `r` in the else
        # arm is easy to miss; `initial` writes `r` too.
        result = self.deliver(
            "module m(input clk, input a, output reg q, output reg r);\n"
            "  initial r = 1'b0;\n"
            "  always @(posedge clk) if (a) q <= 1'b1; else r <= 1'b0;\n"
            "endmodule\n")
        self.assert_kept(result, "another process", "r")

    def test_braceless_case_body_hides_a_second_writer(self):
        result = self.deliver(
            "module m(input clk, input [1:0] s, output reg q, output reg r);\n"
            "  initial r = 1'b0;\n"
            "  always @(posedge clk) case (s)\n"
            "    2'd0: q <= 1'b1;\n"
            "    default: r <= 1'b0;\n"
            "  endcase\n"
            "endmodule\n")
        self.assert_kept(result, "another process")

    def test_braceless_for_body_with_delay_is_not_combinational(self):
        result = self.deliver(
            "module m(input clk, output reg y);\n"
            "  integer i;\n"
            "  always @(posedge clk) for (i = 0; i < 2; i = i + 1) #1 y <= ~y;\n"
            "endmodule\n")
        self.assert_kept(result, "timing control")

    def test_statement_position_task_call_blocks_the_lift(self):
        # A task may write through an output argument, which a token scan cannot
        # see; such a block must not be relabelled.
        result = self.deliver(
            "module m(input clk, output reg q);\n"
            "  task load; output reg value; begin value = 1'b1; end endtask\n"
            "  always @(posedge clk) load(q);\n"
            "endmodule\n")
        self.assert_kept(result, "load")

    def test_two_clocked_writers_keep_their_verilog_spelling(self):
        result = self.deliver(
            "module m(input clk, input a, input b, output reg q);\n"
            "  always @(posedge clk) q <= a;\n"
            "  always @(posedge clk) q <= b;\n"
            "endmodule\n")
        self.assert_kept(result, "another process")

    def test_safe_blocks_are_still_lifted(self):
        result = self.deliver(
            "module m(input clk, input [3:0] a, output reg [3:0] c, output reg y);\n"
            "  integer i;\n"
            "  always @* for (i = 0; i < 4; i = i + 1) c[i] = a[i];\n"
            "  always @(posedge clk) begin\n"
            "    y <= a[0];\n"
            "  end\n"
            "endmodule\n")
        self.assertIn("always_comb", result.content)
        self.assertIn("always_ff", result.content)
        self.assertEqual(result.warnings, [])


if __name__ == "__main__":
    unittest.main()
