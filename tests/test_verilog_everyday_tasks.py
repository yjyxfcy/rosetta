"""Everyday RTL edit flows against the real SystemVerilog projection engine.

The final parse check intentionally uses sv2v, the same parser/converter used
for projection. It checks syntax acceptance, not independent semantic equivalence.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from compat_layer.adapters.eda import EdaVerilogAdapter, SV2V_BIN, sv2v_command


CASES = {
    "parameterized_counter": (
        """module counter #(parameter WIDTH=8)(input logic clk, rst_n, enable,
    output logic [WIDTH-1:0] count);
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) count <= 0;
    else if (enable) count <= count + 1'b1;
  end
endmodule
""",
        "WIDTH = 8", "WIDTH = 12", "WIDTH = 12",
    ),
    "combinational_parity": (
        """module parity #(parameter WIDTH=8)(input logic [WIDTH-1:0] data,
    output logic parity);
  always_comb parity = ^data;
endmodule
""",
        "^data", "~^data", "~^data",
    ),
    "shift_register": (
        """module shift_register(input logic clk, rst_n, load,
    input logic [7:0] din, output logic [7:0] dout);
  logic [7:0] mem [0:3];
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      mem[0] <= 0; mem[1] <= 0; mem[2] <= 0; mem[3] <= 0;
    end else if (load) begin
      mem[0] <= din; mem[1] <= mem[0]; mem[2] <= mem[1]; mem[3] <= mem[2];
    end
  end
  assign dout = mem[3];
endmodule
""",
        "assign dout = mem[3]", "assign dout = mem[2]", "assign dout = mem[2]",
    ),
    "generate_logic_bank": (
        """module and_bank #(parameter LANES=4)(input logic [LANES-1:0] a, b,
    output logic [LANES-1:0] y);
  generate for (genvar i=0; i<LANES; i++) begin: lanes
    assign y[i] = a[i] & b[i];
  end endgenerate
endmodule
""",
        "a[i] & b[i]", "a[i] | b[i]", "a[i] | b[i]",
    ),
}

# These shapes are accepted by the installed sv2v converter and also survive
# Rosetta's reverse leg. They are kept separate from the four edit-oriented
# examples above so parser acceptance is not mistaken for a simulation proof.
ADDITIONAL_ROUNDTRIP_CASES = {
    "enum_and_unique_case": """module m(input logic clk, input logic rst, input logic start, output logic done);
  typedef enum logic [1:0] {IDLE, RUN, DONE} state_t;
  state_t state;
  always_ff @(posedge clk) begin
    if (rst) state <= IDLE;
    else unique case (state)
      IDLE: if (start) state <= RUN;
      RUN: state <= DONE;
      DONE: state <= IDLE;
    endcase
  end
  assign done = (state == DONE);
endmodule
""",
    "packed_struct": """module m(input logic clk, input logic valid, input logic [7:0] data, output logic out_valid);
  typedef struct packed {logic valid; logic [7:0] data;} packet_t;
  packet_t p;
  always_ff @(posedge clk) p <= '{valid: valid, data: data};
  assign out_valid = p.valid;
endmodule
""",
    "function": """module m(input logic [7:0] data, output logic parity);
  function automatic logic parity8(input logic [7:0] x);
    parity8 = ^x;
  endfunction
  assign parity = parity8(data);
endmodule
""",
    "task": """module m(input logic clk, input logic d, output logic q);
  task automatic load(input logic value); q = value; endtask
  always_ff @(posedge clk) load(d);
endmodule
""",
    "package_and_qualified_type": """package cfg;
  parameter int WIDTH = 8;
  typedef logic [WIDTH-1:0] word_t;
endpackage
module m(input cfg::word_t a, output cfg::word_t y);
  assign y = a + 1'b1;
endmodule
""",
    "interface_with_flat_top": """interface bus_if(input logic clk);
  logic valid;
  logic ready;
  modport master(output valid, input ready);
endinterface
module producer(bus_if.master bus);
  assign bus.valid = 1'b1;
endmodule
module top(input logic clk, output logic ready);
  bus_if b(clk);
  producer p(b);
  assign ready = b.ready;
endmodule
""",
    "always_latch": """module m(input logic en, input logic d, output logic q);
  always_latch if (en) q <= d;
endmodule
""",
    "assertion_and_timeunit": """timeunit 1ns;
timeprecision 1ps;
module m(input logic a, input logic b, output logic y);
  always_comb begin
    unique case ({a,b})
      2'b00: y=0;
      2'b01: y=1;
      2'b10: y=1;
      2'b11: y=0;
    endcase
    assert (y == (a ^ b));
  end
endmodule
""",
}


class VerilogEverydayTaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("ROSETTA_SV2V") or shutil.which("sv2v")
        if not configured or not Path(configured).is_file():
            raise unittest.SkipTest("requires the sv2v executable")
        cls.adapter = EdaVerilogAdapter()

    def test_common_rtl_edits_project_and_deliver_as_parseable_systemverilog(self):
        for name, (systemverilog, before, after, expected) in CASES.items():
            with self.subTest(task=name):
                familiar = self.adapter.new_to_old(systemverilog)
                self.assertTrue(familiar.success, familiar.errors)
                self.assertIn(before, familiar.content)
                edited = familiar.content.replace(before, after, 1)
                self.assertNotEqual(edited, familiar.content)

                delivered = self.adapter.old_to_new(edited)
                self.assertTrue(delivered.success, delivered.errors)
                self.assertIn(expected, delivered.content)

                with tempfile.TemporaryDirectory(prefix="rosetta-rtl-task-") as tmp:
                    source = Path(tmp) / "design.sv"
                    source.write_text(delivered.content, encoding="utf-8")
                    parsed = subprocess.run(
                        sv2v_command(source.name), cwd=tmp, capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=45,
                    )
                self.assertEqual(parsed.returncode, 0, parsed.stderr or parsed.stdout)

    def test_additional_synthesizable_shapes_survive_round_trip(self):
        for name, systemverilog in ADDITIONAL_ROUNDTRIP_CASES.items():
            with self.subTest(shape=name):
                familiar = self.adapter.new_to_old(systemverilog)
                self.assertTrue(familiar.success, familiar.errors)

                delivered = self.adapter.old_to_new(familiar.content)
                self.assertTrue(delivered.success, delivered.errors)

                reopened = self.adapter.new_to_old(delivered.content)
                self.assertTrue(reopened.success, reopened.errors)

                with tempfile.TemporaryDirectory(prefix="rosetta-sv-shape-") as tmp:
                    source = Path(tmp) / "design.sv"
                    source.write_text(delivered.content, encoding="utf-8")
                    parsed = subprocess.run(
                        sv2v_command(source.name), cwd=tmp, capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=45,
                    )
                self.assertEqual(parsed.returncode, 0, parsed.stderr or parsed.stdout)


if __name__ == "__main__":
    unittest.main()
