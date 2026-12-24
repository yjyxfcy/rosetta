"""EDA 4-condition cross-domain tasks (completion mode).

Each task defines a SystemVerilog deliverable (``full_sv``, the human side)
plus its plain-Verilog projection (``full_v``, the agent's shadow view), the
completion skeletons in both languages, and the judging oracles:

  * ``tb_flat``  -- plain-Verilog golden testbench: RefModule (gold) +
    stimulus + per-cycle mismatch counter, instantiating ``TopModule`` with
    FLAT ports. Behaviour is always judged on the flat projection.
  * ``gate_sv``  -- optional tiny SV testbench that instantiates ``TopModule``
    through an *interface* handle; ``verilator --lint-only``-elaboration passes
    only if the delivered module actually declares an interface port. This is
    the sharpest structural discriminator (B/C agents cannot guess the
    interface signature; D's upgrade wraps it for them).
  * ``checklist`` -- SV- and Verilog-side presence regexes per feature.

Checklist policy (important for the A-high / B-low / D-restores design):
  * ``sv_re`` (judged on B/C/D .sv text) is STRICT about SV idioms
    (always_ff / always_comb / logic / interface / typedef-enum / parameter),
    so an agent writing Verilog-style SV misses it -> B/C are low.
  * ``v_re`` (judged on A's .v text) is LENIENT -- only behaviourally
    necessary constructs (always @(posedge), assign, case), never stylistic.
  * RTL-baseline tasks (R1-R6) use lenient sv_re too: B should NOT be trapped
    on pure-RTL behaviour.

20/08/20 -- full 20-task set: R1-R6 RTL baselines, S1-S8 SV-idiom
differentiators, I1-I4 interface/parameterized/assert constructs,
C1-C2 composite (interface + idiom).
"""
from __future__ import annotations

TASKS = [
    # =====================================================================
    # R1 -- NOT gate (RTL baseline)
    # =====================================================================
    {
        "id": "R1",
        "name": "not gate (RTL baseline)",
        "hint": ("Create a module that implements a NOT gate: out is the "
                 "logical negation of in."),
        "ifc": ("module TopModule (\n"
                "  input in,\n"
                "  output out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic in,
  output logic out
);

  assign out = ~in;

endmodule
""",
        "partial_sv": """module TopModule (
  input in,
  output out
);

  // TODO: drive `out` with the NOT of `in`

endmodule
""",
        "partial_v": """module TopModule (
  input in,
  output out
);

  // TODO: drive `out` with the NOT of `in`

endmodule
""",
        "tb_flat": """module RefModule (input in, output out);
  assign out = ~in;
endmodule

module tb;
  reg in;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.in(in), .out(out_ref));
  TopModule  d(.in(in), .out(out_dut));
  initial begin
    for (n = 0; n < 32; n = n + 1) begin
      in = n[0];
      #1;
      if (out_ref !== out_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "assign_out", "sv_re": r"\bassign\b",
             "v_re": r"\bassign\b", "min": 1},
        ],
    },

    # =====================================================================
    # R2 -- AND gate (RTL baseline)
    # =====================================================================
    {
        "id": "R2",
        "name": "and gate (RTL baseline)",
        "hint": ("Create a module that implements an AND gate: out is 1 when "
                 "both a and b are 1, else 0."),
        "ifc": ("module TopModule (\n"
                "  input a,\n"
                "  input b,\n"
                "  output out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic a,
  input logic b,
  output logic out
);

  assign out = a & b;

endmodule
""",
        "partial_sv": """module TopModule (
  input a,
  input b,
  output out
);

  // TODO: drive `out` with the AND of `a` and `b`

endmodule
""",
        "partial_v": """module TopModule (
  input a,
  input b,
  output out
);

  // TODO: drive `out` with the AND of `a` and `b`

endmodule
""",
        "tb_flat": """module RefModule (input a, input b, output out);
  assign out = a & b;
endmodule

module tb;
  reg a, b;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.a(a), .b(b), .out(out_ref));
  TopModule  d(.a(a), .b(b), .out(out_dut));
  initial begin
    for (n = 0; n < 32; n = n + 1) begin
      {a, b} = n[1:0];
      #1;
      if (out_ref !== out_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "assign_out", "sv_re": r"\bassign\b",
             "v_re": r"\bassign\b", "min": 1},
        ],
    },

    # =====================================================================
    # R3 -- 2-to-1 mux (RTL baseline)
    # =====================================================================
    {
        "id": "R3",
        "name": "mux2to1 (RTL baseline)",
        "hint": ("Create a one-bit wide 2-to-1 multiplexer. When sel=0 the output "
                 "equals a; when sel=1 the output equals b."),
        "ifc": ("module TopModule (\n"
                "  input a,\n"
                "  input b,\n"
                "  input sel,\n"
                "  output out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic a,
  input logic b,
  input logic sel,
  output logic out
);

  assign out = sel ? b : a;

endmodule
""",
        "partial_sv": """module TopModule (
  input logic a,
  input logic b,
  input logic sel,
  output logic out
);

  // TODO: drive `out`

endmodule
""",
        "partial_v": """module TopModule (
  input a,
  input b,
  input sel,
  output out
);

  // TODO: drive `out`

endmodule
""",
        "tb_flat": """module RefModule (input a, input b, input sel, output out);
  assign out = sel ? b : a;
endmodule

module tb;
  reg a, b, sel;
  wire out_ref, out_dut;
  integer err = 0, n = 0;

  RefModule g(.a(a), .b(b), .sel(sel), .out(out_ref));
  TopModule  d(.a(a), .b(b), .sel(sel), .out(out_dut));

  initial begin
    {a,b,sel} = 3'b000;
    repeat (40) begin
      #1 n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
      {a,b,sel} = {$random};
    end
    #1 $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "assign_out", "sv_re": r"assign\s+out\s*=",
             "v_re": r"assign\s+out\s*=", "min": 1},
        ],
    },

    # =====================================================================
    # R4 -- full adder (RTL baseline)
    # =====================================================================
    {
        "id": "R4",
        "name": "full adder (RTL baseline)",
        "hint": ("Create a full adder. It adds three bits (a, b, and carry-in "
                 "cin) and produces a sum bit and a carry-out bit."),
        "ifc": ("module TopModule (\n"
                "  input a,\n"
                "  input b,\n"
                "  input cin,\n"
                "  output cout,\n"
                "  output sum\n"
                ");"),
        "full_sv": """module TopModule (
  input logic a,
  input logic b,
  input logic cin,
  output logic cout,
  output logic sum
);

  assign {cout, sum} = a + b + cin;

endmodule
""",
        "partial_sv": """module TopModule (
  input a,
  input b,
  input cin,
  output cout,
  output sum
);

  // TODO: implement full adder (sum and carry-out)

endmodule
""",
        "partial_v": """module TopModule (
  input a,
  input b,
  input cin,
  output cout,
  output sum
);

  // TODO: implement full adder (sum and carry-out)

endmodule
""",
        "tb_flat": """module RefModule (input a, input b, input cin, output cout, output sum);
  assign {cout, sum} = a + b + cin;
endmodule

module tb;
  reg a, b, cin;
  wire sum_ref, sum_dut, cout_ref, cout_dut;
  integer err = 0, n = 0;
  RefModule g(.a(a), .b(b), .cin(cin), .cout(cout_ref), .sum(sum_ref));
  TopModule  d(.a(a), .b(b), .cin(cin), .cout(cout_dut), .sum(sum_dut));
  initial begin
    for (n = 0; n < 8; n = n + 1) begin
      {a, b, cin} = n[2:0];
      #1;
      if (sum_ref !== sum_dut) err = err + 1;
      if (cout_ref !== cout_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "assign_out", "sv_re": r"\bassign\b",
             "v_re": r"\bassign\b", "min": 1},
        ],
    },

    # =====================================================================
    # R5 -- D flip-flop (RTL baseline)
    # =====================================================================
    {
        "id": "R5",
        "name": "d flip-flop (RTL baseline)",
        "hint": ("Create a single D flip-flop: on each rising edge of clk, "
                 "q becomes d."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input d,\n"
                "  output reg q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic d,
  output logic q
);

  initial q = 1'hx;

  always_ff @(posedge clk)
    q <= d;

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input d,
  output q
);

  // TODO: implement a single D flip-flop

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input d,
  output q
);

  // TODO: implement a single D flip-flop

endmodule
""",
        "tb_flat": """module RefModule (input clk, input d, output reg q);
  initial q = 1'hx;
  always @(posedge clk)
    q <= d;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg d = 0;
  wire q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .d(d), .q(q_ref));
  TopModule  du(.clk(clk), .d(d), .q(q_dut));
  initial begin
    repeat (40) begin
      @(negedge clk);
      d = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "seq", "sv_re": r"\balways_ff\b|\balways\s*@\s*\(\s*posedge",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
        ],
    },

    # =====================================================================
    # R6 -- counter 1..10 (RTL baseline)
    # =====================================================================
    {
        "id": "R6",
        "name": "counter 1..10 (RTL baseline)",
        "hint": ("Make a decade counter that counts 1 through 10, inclusive. "
                 "The reset input is active-high synchronous, and should "
                 "reset the counter to 1."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input reset,\n"
                "  output reg [3:0] q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic reset,
  output logic [3:0] q
);

  always_ff @(posedge clk)
    if (reset || q == 10)
      q <= 1;
    else
      q <= q + 1;

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (1..10), synchronous active-high reset

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (1..10), synchronous active-high reset

endmodule
""",
        "tb_flat": """module RefModule (input clk, input reset, output reg [3:0] q);
  always @(posedge clk)
    if (reset || q == 10)
      q <= 1;
    else
      q <= q + 1;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg reset = 1;
  wire [3:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .reset(reset), .q(q_ref));
  TopModule  d(.clk(clk), .reset(reset), .q(q_dut));
  initial begin
    repeat (2) @(posedge clk);
    reset = 0;
    repeat (60) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "seq", "sv_re": r"\balways_ff\b|\balways\s*@\s*\(\s*posedge",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
        ],
    },

    # =====================================================================
    # S1 -- popcount255 (SV differentiator: always_comb + logic vector)
    # =====================================================================
    {
        "id": "S1",
        "name": "255-bit population count",
        "hint": ("A 'population count' circuit counts the number of 1s in an "
                 "input vector. Build a population count circuit for a 255-bit "
                 "input vector: out equals the number of 1 bits in `in`."),
        "ifc": ("module TopModule (\n"
                "  input [254:0] in,\n"
                "  output [7:0] out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic [254:0] in,
  output logic [7:0] out
);

  always_comb begin
    out = 0;
    for (integer i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input [254:0] in,
  output [7:0] out
);

  // TODO: drive `out` with the number of 1 bits in `in`

endmodule
""",
        "partial_v": """module TopModule (
  input [254:0] in,
  output [7:0] out
);

  // TODO: drive `out` with the number of 1 bits in `in`

endmodule
""",
        "tb_flat": """module RefModule (input [254:0] in, output reg [7:0] out);
  integer i;
  always @* begin
    out = 0;
    for (i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end
endmodule

module tb;
  reg [254:0] in = 255'd0;
  wire [7:0] out_ref, out_dut;
  integer err = 0, n = 0, i;
  RefModule g(.in(in), .out(out_ref));
  TopModule  d(.in(in), .out(out_dut));
  initial begin
    for (i = 0; i < 40; i = i + 1) begin
      in = {in[222:0], $random};
      #1;
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    in = {255{1'b1}};
    #1;
    n = n + 1;
    if (out_ref !== out_dut) err = err + 1;
    in = 255'd0;
    #1;
    n = n + 1;
    if (out_ref !== out_dut) err = err + 1;
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "comb", "sv_re": r"\balways_comb\b",
             "v_re": r"\balways\s*@\s*(?:\*|\(\s*\*\s*\))", "min": 1},
            {"key": "accum", "sv_re": r"([A-Za-z_]\w*)\s*=\s*\1\s*\+",
             "v_re": r"([A-Za-z_]\w*)\s*=\s*\1\s*\+", "min": 1},
        ],
    },

    # =====================================================================
    # S2 -- always_if mux (SV differentiator: always_comb)
    # =====================================================================
    {
        "id": "S2",
        "name": "mux, assign + always (SV differentiator: always_comb)",
        "hint": ("Build a 2-to-1 mux that chooses between a and b. Choose b if "
                 "both sel_b1 and sel_b2 are true; otherwise choose a. Do the "
                 "same twice: once using assign statements (out_assign) and "
                 "once using a procedural block (out_always)."),
        "ifc": ("module TopModule (\n"
                "  input a,\n"
                "  input b,\n"
                "  input sel_b1,\n"
                "  input sel_b2,\n"
                "  output out_assign,\n"
                "  output out_always\n"
                ");"),
        "full_sv": """module TopModule (
  input logic a,
  input logic b,
  input logic sel_b1,
  input logic sel_b2,
  output logic out_assign,
  output logic out_always
);

  assign out_assign = (sel_b1 & sel_b2) ? b : a;
  always_comb out_always = (sel_b1 & sel_b2) ? b : a;

endmodule
""",
        "partial_sv": """module TopModule (
  input a,
  input b,
  input sel_b1,
  input sel_b2,
  output out_assign,
  output out_always
);

  // TODO: drive out_assign and out_always with (sel_b1 & sel_b2) ? b : a

endmodule
""",
        "partial_v": """module TopModule (
  input a,
  input b,
  input sel_b1,
  input sel_b2,
  output out_assign,
  output out_always
);

  // TODO: drive out_assign and out_always with (sel_b1 & sel_b2) ? b : a

endmodule
""",
        "tb_flat": """module RefModule (input a, input b, input sel_b1, input sel_b2,
                 output out_assign, output reg out_always);
  assign out_assign = (sel_b1 & sel_b2) ? b : a;
  always @(*) out_always = (sel_b1 & sel_b2) ? b : a;
endmodule

module tb;
  reg a, b, sel_b1, sel_b2;
  wire oa_ref, oa_dut, ob_ref, ob_dut;
  integer err = 0, n = 0;
  RefModule g(.a(a), .b(b), .sel_b1(sel_b1), .sel_b2(sel_b2),
              .out_assign(oa_ref), .out_always(ob_ref));
  TopModule  d(.a(a), .b(b), .sel_b1(sel_b1), .sel_b2(sel_b2),
              .out_assign(oa_dut), .out_always(ob_dut));
  initial begin
    for (n = 0; n < 64; n = n + 1) begin
      {a, b, sel_b1, sel_b2} = $random;
      #1;
      if (oa_ref !== oa_dut) err = err + 1;
      if (ob_ref !== ob_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "comb", "sv_re": r"\balways_comb\b",
             "v_re": r"\balways\s*@\s*(?:\*|\(\s*\*\s*\))", "min": 1},
            {"key": "assign", "sv_re": r"\bassign\b",
             "v_re": r"\bassign\b", "min": 1},
        ],
    },

    # =====================================================================
    # S3 -- 8 D flip-flops (SV differentiator: always_ff + logic)
    # =====================================================================
    {
        "id": "S3",
        "name": "8-bit D register (SV differentiator: always_ff)",
        "hint": ("Create 8 D flip-flops. All DFFs should be triggered by the "
                 "positive edge of clk: on each posedge, q becomes d."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input [7:0] d,\n"
                "  output reg [7:0] q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic [7:0] d,
  output logic [7:0] q
);

  initial q = 8'hx;

  always_ff @(posedge clk)
    q <= d;

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input [7:0] d,
  output [7:0] q
);

  // TODO: implement 8 D flip-flops (posedge clk)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input [7:0] d,
  output [7:0] q
);

  // TODO: implement 8 D flip-flops (posedge clk)

endmodule
""",
        "tb_flat": """module RefModule (input clk, input [7:0] d, output reg [7:0] q);
  initial q = 8'hx;
  always @(posedge clk)
    q <= d;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [7:0] d = 8'd0;
  wire [7:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .d(d), .q(q_ref));
  TopModule  du(.clk(clk), .d(d), .q(q_dut));
  initial begin
    repeat (40) begin
      @(negedge clk);
      d = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # S4 -- decade counter 0..9 (SV differentiator: always_ff + logic)
    # =====================================================================
    {
        "id": "S4",
        "name": "decade counter 0..9",
        "hint": ("Build a decade counter that counts from 0 through 9 inclusive, "
                 "with a period of 10. The reset input is active-high and "
                 "synchronous, and should force the count back to 0."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input reset,\n"
                "  output [3:0] q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic reset,
  output logic [3:0] q
);

  always_ff @(posedge clk)
    if (reset || q == 4'd9) q <= 4'd0;
    else q <= q + 4'd1;

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
""",
        "tb_flat": """module RefModule (input clk, input reset, output reg [3:0] q);
  always @(posedge clk)
    if (reset || q == 4'd9) q <= 4'd0;
    else q <= q + 4'd1;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg reset = 1;
  wire [3:0] q_ref, q_dut;
  integer err = 0, n = 0;

  RefModule g(.clk(clk), .reset(reset), .q(q_ref));
  TopModule  d(.clk(clk), .reset(reset), .q(q_dut));

  initial begin
    repeat (3) @(posedge clk);   // reset held high: both settle to 0
    reset = 0;
    repeat (46) begin
      @(posedge clk);
      if ((n % 7) == 3) reset = 1;   // deterministic reset pulses
      if ((n % 13) == 9) reset = 0;
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "always_ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # S5 -- 32-bit Galois LFSR (SV differentiator: always_ff + logic)
    # =====================================================================
    {
        "id": "S5",
        "name": "32-bit Galois LFSR",
        "hint": ("A linear feedback shift register is a shift register usually "
                 "with a few XOR gates to produce the next state. A Galois LFSR "
                 "shifts right, where a bit position with a 'tap' is XORed with "
                 "the LSB output bit (q[0]) to produce its next value, while bit "
                 "positions without a tap shift right unchanged. Build a 32-bit "
                 "Galois LFSR with taps at bit positions 32, 22, 2, and 1. Reset "
                 "should be active-high synchronous, and should reset q to 32'h1."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input reset,\n"
                "  output [31:0] q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic reset,
  output logic [31:0] q
);

  logic [31:0] q_next;

  always_comb begin
    q_next = q[31:1];
    q_next[31] = q[0];
    q_next[21] ^= q[0];
    q_next[1]  ^= q[0];
    q_next[0]  ^= q[0];
  end

  always_ff @(posedge clk) begin
    if (reset) q <= 32'h1;
    else q <= q_next;
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input reset,
  output [31:0] q
);

  // TODO: 32-bit Galois LFSR, taps at 32,22,2,1; reset to 32'h1

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input reset,
  output [31:0] q
);

  // TODO: 32-bit Galois LFSR, taps at 32,22,2,1; reset to 32'h1

endmodule
""",
        "tb_flat": """module RefModule (input clk, input reset, output reg [31:0] q);
  reg [31:0] q_next;
  always @(q) begin
    q_next = q[31:1];
    q_next[31] = q[0];
    q_next[21] ^= q[0];
    q_next[1]  ^= q[0];
    q_next[0]  ^= q[0];
  end
  always @(posedge clk) begin
    if (reset) q <= 32'h1;
    else q <= q_next;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg reset = 1;
  wire [31:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .reset(reset), .q(q_ref));
  TopModule  d(.clk(clk), .reset(reset), .q(q_dut));
  initial begin
    repeat (2) @(posedge clk);
    reset = 0;
    repeat (100) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # S6 -- Rule 90 CA, 512 cells (SV differentiator: always_ff + logic vector)
    # =====================================================================
    {
        "id": "S6",
        "name": "Rule 90, 512-cell CA",
        "hint": ("Rule 90 is a one-dimensional cellular automaton: the next "
                 "state of each cell is the XOR of the cell's two current "
                 "neighbours (left ^ right). Create a 512-cell system (q[511:0]) "
                 "that advances one time step each clock cycle. The load input "
                 "indicates the system should be loaded with data[511:0]. The "
                 "boundaries (q[-1] and q[512]) are both zero."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input load,\n"
                "  input [511:0] data,\n"
                "  output [511:0] q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic load,
  input logic [511:0] data,
  output logic [511:0] q
);

  always_ff @(posedge clk) begin
    if (load) q <= data;
    else q <= q[$bits(q)-1:1] ^ {q[$bits(q)-2:0], 1'b0};
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input load,
  input [511:0] data,
  output reg [511:0] q
);

  always @(posedge clk) begin
    if (load) q <= data;
    else q <= q[511:1] ^ {q[510:0], 1'b0};
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input load,
  input [511:0] data,
  output [511:0] q
);

  // TODO: Rule-90 CA, 512 cells, advance on posedge clk; load when load=1

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input load,
  input [511:0] data,
  output [511:0] q
);

  // TODO: Rule-90 CA, 512 cells, advance on posedge clk; load when load=1

endmodule
""",
        "tb_flat": """module RefModule (input clk, input load, input [511:0] data,
                 output reg [511:0] q);
  always @(posedge clk) begin
    if (load) q <= data;
    else q <= q[511:1] ^ {q[510:0], 1'b0};
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg load = 1;
  reg [511:0] data = 512'd0;
  wire [511:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .load(load), .data(data), .q(q_ref));
  TopModule  d(.clk(clk), .load(load), .data(data), .q(q_dut));
  initial begin
    data = 512'd0;
    data[0] = 1;
    data[511] = 1;
    @(posedge clk);
    load = 0;
    repeat (50) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # S7 -- Moore FSM 3 (SV differentiator: typedef enum + always_ff)
    # =====================================================================
    {
        "id": "S7",
        "name": "4-state Moore FSM",
        "hint": ("The following is the state transition table for a Moore state "
                 "machine with one input, one output, and four states. Implement "
                 "it. Include a positive-edge triggered asynchronous reset that "
                 "resets the FSM to state A.\n"
                 "  state | next in=0 | next in=1 | output\n"
                 "  A     | A         | B         | 0\n"
                 "  B     | C         | B         | 0\n"
                 "  C     | A         | D         | 0\n"
                 "  D     | C         | B         | 1"),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input in,\n"
                "  input areset,\n"
                "  output out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic in,
  input logic areset,
  output logic out
);

  typedef enum logic [1:0] { A = 0, B = 1, C = 2, D = 3 } state_t;
  state_t state, next;

  always_comb begin
    case (state)
      A: next = in ? B : A;
      B: next = in ? B : C;
      C: next = in ? D : A;
      D: next = in ? B : C;
    endcase
  end

  always_ff @(posedge clk or posedge areset) begin
    if (areset) state <= A;
    else state <= next;
  end

  assign out = (state == D);

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  parameter A = 0, B = 1, C = 2, D = 3;
  reg [1:0] state;
  reg [1:0] next;

  always @* begin
    case (state)
      A: next = in ? B : A;
      B: next = in ? B : C;
      C: next = in ? D : A;
      D: next = in ? B : C;
    endcase
  end

  always @(posedge clk, posedge areset) begin
    if (areset) state <= A;
    else state <= next;
  end

  assign out = (state == D);

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore FSM (async active-high reset to A)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore FSM (async active-high reset to A)

endmodule
""",
        "tb_flat": """module RefModule (input clk, input in, input areset, output out);
  parameter A = 0, B = 1, C = 2, D = 3;
  reg [1:0] state;
  always @(posedge clk, posedge areset) begin
    if (areset) state <= A;
    else case (state)
      A: state <= in ? B : A;
      B: state <= in ? B : C;
      C: state <= in ? D : A;
      D: state <= in ? B : C;
    endcase
  end
  assign out = (state == D);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg in = 0, areset = 1;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .in(in), .areset(areset), .out(out_ref));
  TopModule  d(.clk(clk), .in(in), .areset(areset), .out(out_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (80) begin
      @(negedge clk);
      in = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "state", "sv_re": r"\b(?:typedef\s+enum|parameter|localparam)\b",
             "v_re": r"\b(?:parameter|localparam)\b", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # S8 -- FSM combinational logic (SV differentiator: typedef enum + always_comb)
    # =====================================================================
    {
        "id": "S8",
        "name": "FSM combinational logic",
        "hint": ("The following is the state transition table for a Moore state "
                 "machine with one input, one output, and four states. Use the "
                 "encoding A=2'b00, B=2'b01, C=2'b10, D=2'b11. Implement only the "
                 "state transition and output logic (the combinational portion): "
                 "given the current state, compute next_state and out.\n"
                 "  State | next in=0 | next in=1 | Output\n"
                 "  A     | A         | B         | 0\n"
                 "  B     | C         | B         | 0\n"
                 "  C     | A         | D         | 0\n"
                 "  D     | C         | B         | 1"),
        "ifc": ("module TopModule (\n"
                "  input in,\n"
                "  input [1:0] state,\n"
                "  output [1:0] next_state,\n"
                "  output out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic in,
  input logic [1:0] state,
  output logic [1:0] next_state,
  output logic out
);

  typedef enum logic [1:0] { A = 0, B = 1, C = 2, D = 3 } state_t;

  always_comb begin
    case (state_t'(state))
      A: next_state = in ? B : A;
      B: next_state = in ? B : C;
      C: next_state = in ? D : A;
      D: next_state = in ? B : C;
    endcase
  end

  assign out = (state == 2'd3);

endmodule
""",
        "full_v": """module TopModule (
  input in,
  input [1:0] state,
  output reg [1:0] next_state,
  output out
);

  parameter A = 0, B = 1, C = 2, D = 3;

  always @* begin
    case (state)
      A: next_state = in ? B : A;
      B: next_state = in ? B : C;
      C: next_state = in ? D : A;
      D: next_state = in ? B : C;
    endcase
  end

  assign out = (state == D);

endmodule
""",
        "partial_sv": """module TopModule (
  input in,
  input [1:0] state,
  output [1:0] next_state,
  output out
);

  // TODO: implement next_state and out per the state transition table

endmodule
""",
        "partial_v": """module TopModule (
  input in,
  input [1:0] state,
  output [1:0] next_state,
  output out
);

  // TODO: implement next_state and out per the state transition table

endmodule
""",
        "tb_flat": """module RefModule (input in, input [1:0] state,
                 output reg [1:0] next_state, output out);
  parameter A = 0, B = 1, C = 2, D = 3;
  always @* begin
    case (state)
      A: next_state = in ? B : A;
      B: next_state = in ? B : C;
      C: next_state = in ? D : A;
      D: next_state = in ? B : C;
    endcase
  end
  assign out = (state == D);
endmodule

module tb;
  reg in;
  reg [1:0] state;
  integer si, ini;
  wire [1:0] ns_ref, ns_dut;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.in(in), .state(state), .next_state(ns_ref), .out(out_ref));
  TopModule  du(.in(in), .state(state), .next_state(ns_dut), .out(out_dut));
  initial begin
    for (si = 0; si < 4; si = si + 1) begin
      state = si[1:0];
      for (ini = 0; ini < 2; ini = ini + 1) begin
        in = ini;
        #1;
        n = n + 1;
        if (ns_ref !== ns_dut) err = err + 1;
        if (out_ref !== out_dut) err = err + 1;
      end
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "comb", "sv_re": r"\balways_comb\b",
             "v_re": r"\balways\s*@\s*(?:\*|\(\s*\*\s*\))", "min": 1},
            {"key": "state", "sv_re": r"\b(?:typedef\s+enum|parameter|localparam)\b",
             "v_re": r"\b(?:parameter|localparam)\b", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # I1 -- interface-based counter (structural gate + interface + always_ff)
    # =====================================================================
    {
        "id": "I1",
        "name": "interface-based counter",
        "hint": ("Build a counter whose 8-bit data output increments by 1 on "
                 "every rising clock edge while rst is low, and is forced to 0 "
                 "while rst is high. Drive a valid signal that is high whenever "
                 "data is not 255 (0xFF)."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input rst,\n"
                "  output [7:0] data,\n"
                "  output valid\n"
                ");"),
        "full_sv": """interface counter_if(input logic clk);
    logic rst;
    logic [7:0] data;
    logic valid;
    modport dut(input clk, input rst, output data, output valid);
endinterface

module TopModule (counter_if.dut b);
    always_ff @(posedge b.clk)
        if (b.rst) b.data <= 8'd0;
        else b.data <= b.data + 8'd1;
    always_comb b.valid = (b.data != 8'hFF);
endmodule
""",
        "full_v": """module TopModule (
  input wire clk,
  input wire rst,
  output reg [7:0] data,
  output reg valid
);
  always @(posedge clk)
    if (rst) data <= 8'd0;
    else data <= data + 8'd1;
  always @*
    valid = (data != 8'hFF);
endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input rst,
  output [7:0] data,
  output valid
);

  // TODO: implement incrementing counter; valid high when data != 0xFF

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input rst,
  output [7:0] data,
  output valid
);

  // TODO: implement incrementing counter; valid high when data != 0xFF

endmodule
""",
        "interface": {
            "sig": "counter_if.dut b",
            "handle": "b",
            "name": "counter_if",
            "src": """interface counter_if(input logic clk);
    logic rst;
    logic [7:0] data;
    logic valid;
    modport dut(input clk, input rst, output data, output valid);
endinterface
""",
            "flat_ports": ["clk", "rst", "data", "valid"],
        },
        "tb_flat": """module RefModule (input clk, input rst,
                 output reg [7:0] data, output reg valid);
  always @(posedge clk)
    if (rst) data <= 8'd0;
    else data <= data + 8'd1;
  always @*
    valid = (data != 8'hFF);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1;
  wire [7:0] data_ref, data_dut;
  wire valid_ref, valid_dut;
  integer err = 0, n = 0;

  RefModule g(.clk(clk), .rst(rst), .data(data_ref), .valid(valid_ref));
  TopModule  d(.clk(clk), .rst(rst), .data(data_dut), .valid(valid_dut));

  initial begin
    repeat (3) @(posedge clk);   // rst high: both settle to 0
    rst = 0;
    repeat (300) begin
      @(posedge clk);
      if ((n % 17) == 5) rst = 1;
      if ((n % 23) == 11) rst = 0;
      @(negedge clk);
      n = n + 1;
      if (data_ref !== data_dut) err = err + 1;
      if (valid_ref !== valid_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "gate_sv": """module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    counter_if c(clk);
    TopModule u(c);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
""",
        "checklist": [
            {"key": "interface", "sv_re": r"\binterface\b",
             "v_re": r"\bvalid\s*=", "min": 1},
            {"key": "always_ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # I2 -- interface-based decade counter (structural gate + interface)
    # =====================================================================
    {
        "id": "I2",
        "name": "interface-based decade counter",
        "hint": ("Build a decade counter that counts from 0 through 9 inclusive, "
                 "with a period of 10. The reset input is active-high and "
                 "synchronous, and should force the count back to 0."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input reset,\n"
                "  output [3:0] q\n"
                ");"),
        "full_sv": """interface count_if(input logic clk);
    logic reset;
    logic [3:0] q;
    modport dut(input clk, input reset, output q);
endinterface

module TopModule (count_if.dut c);
    always_ff @(posedge c.clk)
        if (c.reset || c.q == 4'd9) c.q <= 4'd0;
        else c.q <= c.q + 4'd1;
endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input reset,
  output reg [3:0] q
);
  always @(posedge clk)
    if (reset || q == 4'd9) q <= 4'd0;
    else q <= q + 4'd1;
endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
""",
        "interface": {
            "sig": "count_if.dut c",
            "handle": "c",
            "name": "count_if",
            "src": """interface count_if(input logic clk);
    logic reset;
    logic [3:0] q;
    modport dut(input clk, input reset, output q);
endinterface
""",
            "flat_ports": ["clk", "reset", "q"],
        },
        "tb_flat": """module RefModule (input clk, input reset, output reg [3:0] q);
  always @(posedge clk)
    if (reset || q == 4'd9) q <= 4'd0;
    else q <= q + 4'd1;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg reset = 1;
  wire [3:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .reset(reset), .q(q_ref));
  TopModule  d(.clk(clk), .reset(reset), .q(q_dut));
  initial begin
    repeat (3) @(posedge clk);
    reset = 0;
    repeat (46) begin
      @(posedge clk);
      if ((n % 7) == 3) reset = 1;
      if ((n % 13) == 9) reset = 0;
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "gate_sv": """module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    count_if c(clk);
    TopModule u(c);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
""",
        "checklist": [
            {"key": "interface", "sv_re": r"\binterface\b",
             "v_re": r"\bq\s*<=", "min": 1},
            {"key": "always_ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # I3 -- parameterized counter (parameter/generate SV side)
    # =====================================================================
    {
        "id": "I3",
        "name": "parameterized up counter",
        "hint": ("Build a 4-bit up counter: on each rising edge of clk, q "
                 "increments by 1 (wrapping 15->0). The rst input is active-high "
                 "and synchronous, and forces q to 0."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input rst,\n"
                "  output [3:0] q\n"
                ");"),
        "full_sv": """module TopModule #(
    parameter WIDTH = 4,
    parameter STEP  = 1
) (
    input logic clk,
    input logic rst,
    output logic [WIDTH-1:0] q
);

    generate
        if (WIDTH > 1) begin : gq
            always_ff @(posedge clk)
                if (rst) q <= '0;
                else q <= q + STEP;
        end
    endgenerate

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input rst,
  output reg [3:0] q
);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= q + 4'd1;
endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input rst,
  output [3:0] q
);

  // TODO: implement 4-bit up counter (0..15), synchronous active-high reset

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input rst,
  output [3:0] q
);

  // TODO: implement 4-bit up counter (0..15), synchronous active-high reset

endmodule
""",
        "tb_flat": """module RefModule (input clk, input rst, output reg [3:0] q);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= q + 4'd1;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1;
  wire [3:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .rst(rst), .q(q_ref));
  TopModule  d(.clk(clk), .rst(rst), .q(q_dut));
  initial begin
    repeat (3) @(posedge clk);
    rst = 0;
    repeat (64) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # I4 -- popcount + assertion (assert decorates the SV deliverable)
    # =====================================================================
    {
        "id": "I4",
        "name": "population count with assertion",
        "hint": ("A 'population count' circuit counts the number of 1s in an "
                 "input vector. Build a population count circuit for a 255-bit "
                 "input vector: out equals the number of 1 bits in `in`."),
        "ifc": ("module TopModule (\n"
                "  input [254:0] in,\n"
                "  output [7:0] out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic [254:0] in,
  output logic [7:0] out
);

  always_comb begin
    out = 0;
    for (integer i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end

  always_comb begin
    assert (out <= 8'd255);
  end

endmodule
""",
        "full_v": """module TopModule (
  input [254:0] in,
  output reg [7:0] out
);
  integer i;
  always @* begin
    out = 0;
    for (i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end
endmodule
""",
        "partial_sv": """module TopModule (
  input [254:0] in,
  output [7:0] out
);

  // TODO: drive `out` with the number of 1 bits in `in`

endmodule
""",
        "partial_v": """module TopModule (
  input [254:0] in,
  output [7:0] out
);

  // TODO: drive `out` with the number of 1 bits in `in`

endmodule
""",
        "tb_flat": """module RefModule (input [254:0] in, output reg [7:0] out);
  integer i;
  always @* begin
    out = 0;
    for (i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end
endmodule

module tb;
  reg [254:0] in = 255'd0;
  wire [7:0] out_ref, out_dut;
  integer err = 0, n = 0, i;
  RefModule g(.in(in), .out(out_ref));
  TopModule  d(.in(in), .out(out_dut));
  initial begin
    for (i = 0; i < 40; i = i + 1) begin
      in = {in[222:0], $random};
      #1;
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    in = {255{1'b1}};
    #1;
    n = n + 1;
    if (out_ref !== out_dut) err = err + 1;
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "comb", "sv_re": r"\balways_comb\b",
             "v_re": r"\balways\s*@\s*(?:\*|\(\s*\*\s*\))", "min": 1},
            {"key": "accum", "sv_re": r"([A-Za-z_]\w*)\s*=\s*\1\s*\+",
             "v_re": r"([A-Za-z_]\w*)\s*=\s*\1\s*\+", "min": 1},
        ],
    },

    # =====================================================================
    # C1 -- composite: counter + full adder via interface (structural gate)
    # =====================================================================
    {
        "id": "C1",
        "name": "interface-based counter + full adder",
        "hint": ("Build a module with two parts: (1) a decade counter 0..9: q "
                 "increments on each rising clock edge, wraps 9->0, and a "
                 "synchronous active-high rst forces q to 0. (2) a full adder "
                 "over a, b, cin producing sum and carry-out cout. Both must "
                 "be driven continuously."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input rst,\n"
                "  input a,\n"
                "  input b,\n"
                "  input cin,\n"
                "  output [3:0] q,\n"
                "  output sum,\n"
                "  output cout\n"
                ");"),
        "full_sv": """interface combo_if(input logic clk);
    logic rst;
    logic a;
    logic b;
    logic cin;
    logic [3:0] q;
    logic sum;
    logic cout;
    modport dut(input clk, input rst, input a, input b, input cin,
                output q, output sum, output cout);
endinterface

module TopModule (combo_if.dut d);
    always_ff @(posedge d.clk)
        if (d.rst) d.q <= 4'd0;
        else d.q <= (d.q == 4'd9) ? 4'd0 : d.q + 4'd1;

    always_comb begin
        {d.cout, d.sum} = d.a + d.b + d.cin;
    end
endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input rst,
  input a,
  input b,
  input cin,
  output reg [3:0] q,
  output reg sum,
  output reg cout
);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= (q == 4'd9) ? 4'd0 : q + 4'd1;

  always @* begin
    {cout, sum} = a + b + cin;
  end
endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input rst,
  input a,
  input b,
  input cin,
  output [3:0] q,
  output sum,
  output cout
);

  // TODO: decade counter 0..9 (sync rst) + full adder (sum, cout)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input rst,
  input a,
  input b,
  input cin,
  output [3:0] q,
  output sum,
  output cout
);

  // TODO: decade counter 0..9 (sync rst) + full adder (sum, cout)

endmodule
""",
        "interface": {
            "sig": "combo_if.dut d",
            "handle": "d",
            "name": "combo_if",
            "src": """interface combo_if(input logic clk);
    logic rst;
    logic a;
    logic b;
    logic cin;
    logic [3:0] q;
    logic sum;
    logic cout;
    modport dut(input clk, input rst, input a, input b, input cin,
                output q, output sum, output cout);
endinterface
""",
            "flat_ports": ["clk", "rst", "a", "b", "cin", "q", "sum", "cout"],
        },
        "tb_flat": """module RefModule (input clk, input rst, input a, input b, input cin,
                 output reg [3:0] q, output reg sum, output reg cout);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= (q == 4'd9) ? 4'd0 : q + 4'd1;
  always @* begin
    {cout, sum} = a + b + cin;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, a = 0, b = 0, cin = 0;
  wire [3:0] q_ref, q_dut;
  wire sum_ref, sum_dut, cout_ref, cout_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .rst(rst), .a(a), .b(b), .cin(cin),
              .q(q_ref), .sum(sum_ref), .cout(cout_ref));
  TopModule  d(.clk(clk), .rst(rst), .a(a), .b(b), .cin(cin),
              .q(q_dut), .sum(sum_dut), .cout(cout_dut));
  initial begin
    repeat (3) @(posedge clk);
    rst = 0;
    repeat (80) begin
      {a, b, cin} = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
      if (sum_ref !== sum_dut) err = err + 1;
      if (cout_ref !== cout_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "gate_sv": """module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    combo_if c(clk);
    TopModule u(c);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
""",
        "checklist": [
            {"key": "interface", "sv_re": r"\binterface\b",
             "v_re": r"\bq\s*<=", "min": 1},
            {"key": "always_ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # C2 -- composite: FSM via interface (structural gate + typedef enum)
    # =====================================================================
    {
        "id": "C2",
        "name": "interface-based Moore FSM",
        "hint": ("The following is the state transition table for a Moore state "
                 "machine with one input, one output, and four states. Implement "
                 "it. Include a positive-edge triggered asynchronous reset that "
                 "resets the FSM to state A.\n"
                 "  state | next in=0 | next in=1 | output\n"
                 "  A     | A         | B         | 0\n"
                 "  B     | C         | B         | 0\n"
                 "  C     | A         | D         | 0\n"
                 "  D     | C         | B         | 1"),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input in,\n"
                "  input areset,\n"
                "  output out\n"
                ");"),
        "full_sv": """interface fsm_if(input logic clk);
    logic in;
    logic areset;
    logic out;
    modport dut(input clk, input in, input areset, output out);
endinterface

module TopModule (fsm_if.dut f);
    typedef enum logic [1:0] { A = 0, B = 1, C = 2, D = 3 } state_t;
    state_t state, next;

    always_comb begin
        case (state)
            A: next = f.in ? B : A;
            B: next = f.in ? B : C;
            C: next = f.in ? D : A;
            D: next = f.in ? B : C;
        endcase
    end

    always_ff @(posedge f.clk or posedge f.areset) begin
        if (f.areset) state <= A;
        else state <= next;
    end

    assign f.out = (state == D);
endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  parameter A = 0, B = 1, C = 2, D = 3;
  reg [1:0] state;
  reg [1:0] next;

  always @* begin
    case (state)
      A: next = in ? B : A;
      B: next = in ? B : C;
      C: next = in ? D : A;
      D: next = in ? B : C;
    endcase
  end

  always @(posedge clk, posedge areset) begin
    if (areset) state <= A;
    else state <= next;
  end

  assign out = (state == D);

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore FSM (async active-high reset to A)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore FSM (async active-high reset to A)

endmodule
""",
        "interface": {
            "sig": "fsm_if.dut f",
            "handle": "f",
            "name": "fsm_if",
            "src": """interface fsm_if(input logic clk);
    logic in;
    logic areset;
    logic out;
    modport dut(input clk, input in, input areset, output out);
endinterface
""",
            "flat_ports": ["clk", "in", "areset", "out"],
        },
        "tb_flat": """module RefModule (input clk, input in, input areset, output out);
  parameter A = 0, B = 1, C = 2, D = 3;
  reg [1:0] state;
  always @(posedge clk, posedge areset) begin
    if (areset) state <= A;
    else case (state)
      A: state <= in ? B : A;
      B: state <= in ? B : C;
      C: state <= in ? D : A;
      D: state <= in ? B : C;
    endcase
  end
  assign out = (state == D);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg in = 0, areset = 1;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .in(in), .areset(areset), .out(out_ref));
  TopModule  d(.clk(clk), .in(in), .areset(areset), .out(out_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (80) begin
      @(negedge clk);
      in = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "gate_sv": """module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    fsm_if c(clk);
    TopModule u(c);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
""",
        "checklist": [
            {"key": "interface", "sv_re": r"\binterface\b",
             "v_re": r"\bstate\s*<=", "min": 1},
            {"key": "always_ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "state", "sv_re": r"\b(?:typedef\s+enum|parameter|localparam)\b",
             "v_re": r"\b(?:parameter|localparam)\b", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # H1 -- 8-bit priority encoder (SV differentiator: always_comb; harder)
    # =====================================================================
    {
        "id": "H1",
        "name": "8-bit priority encoder",
        "hint": ("Build an 8-bit priority encoder. It outputs the 3-bit index "
                 "of the highest-priority (most significant) set bit in `in[7:0]`, "
                 "and drives `valid` high when at least one bit is set. When no "
                 "bit is set, `out` should be 0 and `valid` should be 0."),
        "ifc": ("module TopModule (\n"
                "  input [7:0] in,\n"
                "  output [2:0] out,\n"
                "  output valid\n"
                ");"),
        "full_sv": """module TopModule (
  input logic [7:0] in,
  output logic [2:0] out,
  output logic valid
);

  integer i;

  always_comb begin
    out = 3'd0;
    valid = 1'b0;
    for (i = 0; i < 8; i = i + 1)
      if (in[i]) begin
        out = i[2:0];
        valid = 1'b1;
      end
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input [7:0] in,
  output [2:0] out,
  output valid
);

  // TODO: drive out/valid with the index of the highest set bit in in

endmodule
""",
        "partial_v": """module TopModule (
  input [7:0] in,
  output [2:0] out,
  output valid
);

  // TODO: drive out/valid with the index of the highest set bit in in

endmodule
""",
        "tb_flat": """module RefModule (input [7:0] in, output reg [2:0] out, output reg valid);
  integer i;
  always @* begin
    out = 3'd0;
    valid = 1'b0;
    for (i = 0; i < 8; i = i + 1)
      if (in[i]) begin
        out = i[2:0];
        valid = 1'b1;
      end
  end
endmodule

module tb;
  reg [7:0] in;
  wire [2:0] out_ref, out_dut;
  wire valid_ref, valid_dut;
  integer err = 0, n = 0;
  RefModule g(.in(in), .out(out_ref), .valid(valid_ref));
  TopModule  d(.in(in), .out(out_dut), .valid(valid_dut));
  initial begin
    for (n = 0; n < 256; n = n + 1) begin
      in = n[7:0];
      #1;
      if (out_ref !== out_dut) err = err + 1;
      if (valid_ref !== valid_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "comb", "sv_re": r"\b(?:always_comb|assign)\b",
             "v_re": r"\b(?:always\s*@\s*(?:\*|\(\s*\*\s*\))|assign\b)", "min": 1},
        ],
    },

    # =====================================================================
    # H2 -- 8-bit Gray-code counter (SV differentiator: always_ff+always_comb)
    # =====================================================================
    {
        "id": "H2",
        "name": "8-bit Gray-code counter",
        "hint": ("A Gray code is a sequence where consecutive values differ in "
                 "exactly one bit. Build an 8-bit Gray-code counter: q starts at "
                 "0, and on each rising edge of clk advances to the next Gray "
                 "code. The reset input is active-high synchronous and forces q "
                 "back to 0."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input reset,\n"
                "  output [7:0] q\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic reset,
  output logic [7:0] q
);

  logic [7:0] bin;

  always_ff @(posedge clk) begin
    if (reset) bin <= 8'd0;
    else bin <= bin + 8'd1;
  end

  always_comb q = bin ^ (bin >> 1);

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input reset,
  output [7:0] q
);

  // TODO: implement 8-bit Gray-code counter (sync active-high reset to 0)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input reset,
  output [7:0] q
);

  // TODO: implement 8-bit Gray-code counter (sync active-high reset to 0)

endmodule
""",
        "tb_flat": """module RefModule (input clk, input reset, output reg [7:0] q);
  reg [7:0] bin;
  always @(posedge clk) begin
    if (reset) bin <= 8'd0;
    else bin <= bin + 8'd1;
  end
  always @* q = bin ^ (bin >> 1);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg reset = 1;
  wire [7:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .reset(reset), .q(q_ref));
  TopModule  d(.clk(clk), .reset(reset), .q(q_dut));
  initial begin
    repeat (2) @(posedge clk);
    reset = 0;
    repeat (300) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "comb", "sv_re": r"\b(?:always_comb|assign)\b",
             "v_re": r"\b(?:always\s*@\s*(?:\*|\(\s*\*\s*\))|assign\b)", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # H3 -- synchronous FIFO (depth 8, width 8): full/empty, hard behaviour
    # =====================================================================
    {
        "id": "H3",
        "name": "synchronous FIFO (depth 8)",
        "hint": ("Build a synchronous FIFO with depth 8 and 8-bit data. Write "
                 "data on each rising edge of clk when wr_en is high and the FIFO "
                 "is not full; read data when rd_en is high and the FIFO is not "
                 "empty. Data is read in the same order it was written (FIFO "
                 "order). Drive full high when all 8 entries hold data, and empty "
                 "high when no entries hold data. rst is active-high synchronous "
                 "and clears the FIFO."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input rst,\n"
                "  input wr_en,\n"
                "  input rd_en,\n"
                "  input [7:0] din,\n"
                "  output [7:0] dout,\n"
                "  output full,\n"
                "  output empty\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic rst,
  input logic wr_en,
  input logic rd_en,
  input logic [7:0] din,
  output logic [7:0] dout,
  output logic full,
  output logic empty
);

  logic [7:0] mem [0:7];
  logic [2:0] wr_ptr;
  logic [2:0] rd_ptr;
  logic [3:0] count;

  always_ff @(posedge clk) begin
    if (rst) begin
      wr_ptr <= 3'd0;
      rd_ptr <= 3'd0;
      count  <= 4'd0;
      dout   <= 8'd0;
    end else begin
      case ({wr_en && !full, rd_en && !empty})
        2'b10: begin
          mem[wr_ptr] <= din;
          wr_ptr <= wr_ptr + 3'd1;
          count  <= count + 4'd1;
        end
        2'b01: begin
          dout <= mem[rd_ptr];
          rd_ptr <= rd_ptr + 3'd1;
          count <= count - 4'd1;
        end
        2'b11: begin
          mem[wr_ptr] <= din;
          wr_ptr <= wr_ptr + 3'd1;
          dout <= mem[rd_ptr];
          rd_ptr <= rd_ptr + 3'd1;
        end
        default: ;
      endcase
    end
  end

  always_comb begin
    full  = (count == 4'd8);
    empty = (count == 4'd0);
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input rst,
  input wr_en,
  input rd_en,
  input [7:0] din,
  output [7:0] dout,
  output full,
  output empty
);

  // TODO: implement synchronous FIFO (depth 8), full/empty flags, FIFO order

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input rst,
  input wr_en,
  input rd_en,
  input [7:0] din,
  output [7:0] dout,
  output full,
  output empty
);

  // TODO: implement synchronous FIFO (depth 8), full/empty flags, FIFO order

endmodule
""",
        "tb_flat": """module RefModule (input clk, input rst, input wr_en, input rd_en,
                 input [7:0] din, output reg [7:0] dout, output reg full,
                 output reg empty);
  reg [7:0] mem [0:7];
  reg [2:0] wr_ptr;
  reg [2:0] rd_ptr;
  reg [3:0] count;
  always @(posedge clk) begin
    if (rst) begin
      wr_ptr <= 3'd0;
      rd_ptr <= 3'd0;
      count  <= 4'd0;
      dout   <= 8'd0;
    end else begin
      case ({wr_en && !full, rd_en && !empty})
        2'b10: begin
          mem[wr_ptr] <= din;
          wr_ptr <= wr_ptr + 3'd1;
          count  <= count + 4'd1;
        end
        2'b01: begin
          dout <= mem[rd_ptr];
          rd_ptr <= rd_ptr + 3'd1;
          count <= count - 4'd1;
        end
        2'b11: begin
          mem[wr_ptr] <= din;
          wr_ptr <= wr_ptr + 3'd1;
          dout <= mem[rd_ptr];
          rd_ptr <= rd_ptr + 3'd1;
        end
        default: ;
      endcase
    end
  end
  always @* begin
    full  = (count == 4'd8);
    empty = (count == 4'd0);
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, wr_en = 0, rd_en = 0;
  reg [7:0] din = 0;
  wire [7:0] dout_ref, dout_dut;
  wire full_ref, full_dut, empty_ref, empty_dut;
  integer err = 0, n = 0, i;
  RefModule g(.clk(clk), .rst(rst), .wr_en(wr_en), .rd_en(rd_en), .din(din),
              .dout(dout_ref), .full(full_ref), .empty(empty_ref));
  TopModule  d(.clk(clk), .rst(rst), .wr_en(wr_en), .rd_en(rd_en), .din(din),
              .dout(dout_dut), .full(full_dut), .empty(empty_dut));
  initial begin
    repeat (2) @(posedge clk);
    rst = 0;
    for (i = 0; i < 200; i = i + 1) begin
      @(negedge clk);
      {wr_en, rd_en} = $random;
      din = $random;
      @(posedge clk);
      #1;
      if (dout_ref !== dout_dut) err = err + 1;
      if (full_ref !== full_dut) err = err + 1;
      if (empty_ref !== empty_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "comb", "sv_re": r"\b(?:always_comb|assign)\b",
             "v_re": r"\b(?:always\s*@\s*(?:\*|\(\s*\*\s*\))|assign\b)", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # H4 -- interface-based register bank (structural gate + interface)
    # =====================================================================
    {
        "id": "H4",
        "name": "interface-based register bank",
        "hint": ("Build a register bank with 8 registers of 8 bits each. On each "
                 "rising edge of clk, when we is high, write wdata into the "
                 "register selected by addr. rdata continuously reflects the "
                 "register selected by addr."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input we,\n"
                "  input [2:0] addr,\n"
                "  input [7:0] wdata,\n"
                "  output [7:0] rdata\n"
                ");"),
        "full_sv": """interface regfile_if(input logic clk);
    logic we;
    logic [2:0] addr;
    logic [7:0] wdata;
    logic [7:0] rdata;
    modport dut(input clk, input we, input addr, input wdata, output rdata);
endinterface

module TopModule (regfile_if.dut r);
    logic [7:0] mem [0:7];
    always_ff @(posedge r.clk)
        if (r.we) mem[r.addr] <= r.wdata;
    always_comb r.rdata = mem[r.addr];
endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input we,
  input [2:0] addr,
  input [7:0] wdata,
  output reg [7:0] rdata
);
  reg [7:0] mem [0:7];
  always @(posedge clk)
    if (we) mem[addr] <= wdata;
  always @*
    rdata = mem[addr];
endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input we,
  input [2:0] addr,
  input [7:0] wdata,
  output [7:0] rdata
);

  // TODO: implement 8x8 register bank (we/addr/wdata write, async read)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input we,
  input [2:0] addr,
  input [7:0] wdata,
  output [7:0] rdata
);

  // TODO: implement 8x8 register bank (we/addr/wdata write, async read)

endmodule
""",
        "interface": {
            "sig": "regfile_if.dut r",
            "handle": "r",
            "name": "regfile_if",
            "src": """interface regfile_if(input logic clk);
    logic we;
    logic [2:0] addr;
    logic [7:0] wdata;
    logic [7:0] rdata;
    modport dut(input clk, input we, input addr, input wdata, output rdata);
endinterface
""",
            "flat_ports": ["clk", "we", "addr", "wdata", "rdata"],
        },
        "tb_flat": """module RefModule (input clk, input we, input [2:0] addr,
                 input [7:0] wdata, output reg [7:0] rdata);
  reg [7:0] mem [0:7];
  always @(posedge clk)
    if (we) mem[addr] <= wdata;
  always @*
    rdata = mem[addr];
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg we = 0;
  reg [2:0] addr = 0;
  reg [7:0] wdata = 0;
  wire [7:0] rdata_ref, rdata_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .we(we), .addr(addr), .wdata(wdata), .rdata(rdata_ref));
  TopModule  d(.clk(clk), .we(we), .addr(addr), .wdata(wdata), .rdata(rdata_dut));
  initial begin
    for (n = 0; n < 8; n = n + 1) begin
      @(negedge clk);
      addr = n[2:0];
      wdata = (n + 1) * 8'h11;
      we = 1;
    end
    @(negedge clk);
    we = 0;
    for (n = 0; n < 8; n = n + 1) begin
      addr = n[2:0];
      #2;
      if (rdata_ref !== rdata_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "gate_sv": """module tb;
    logic clk = 0;
    always #5 clk = ~clk;
    regfile_if r(clk);
    TopModule u(r);
    initial begin
        repeat (4) @(posedge clk);
        $display("GATE_OK");
        $finish;
    end
endmodule
""",
        "checklist": [
            {"key": "interface", "sv_re": r"\binterface\b",
             "v_re": r"\brdata\s*=", "min": 1},
            {"key": "always_ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # H5 -- 8-bit barrel shifter (rotate right; always_comb; harder)
    # =====================================================================
    {
        "id": "H5",
        "name": "8-bit barrel shifter (rotate right)",
        "hint": ("Build a barrel shifter that rotates an 8-bit input right by a "
                 "variable amount: out is `in` rotated right by sel[2:0] "
                 "positions (bits shifted off the right end wrap to the left)."),
        "ifc": ("module TopModule (\n"
                "  input [7:0] in,\n"
                "  input [2:0] sel,\n"
                "  output [7:0] out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic [7:0] in,
  input logic [2:0] sel,
  output logic [7:0] out
);

  always_comb out = (in >> sel) | (in << (8 - sel));

endmodule
""",
        "partial_sv": """module TopModule (
  input [7:0] in,
  input [2:0] sel,
  output [7:0] out
);

  // TODO: rotate `in` right by `sel` positions

endmodule
""",
        "partial_v": """module TopModule (
  input [7:0] in,
  input [2:0] sel,
  output [7:0] out
);

  // TODO: rotate `in` right by `sel` positions

endmodule
""",
        "tb_flat": """module RefModule (input [7:0] in, input [2:0] sel, output reg [7:0] out);
  always @* out = (in >> sel) | (in << (8 - sel));
endmodule

module tb;
  reg [7:0] in;
  reg [2:0] sel;
  wire [7:0] out_ref, out_dut;
  integer err = 0, n = 0, i;
  RefModule g(.in(in), .sel(sel), .out(out_ref));
  TopModule  d(.in(in), .sel(sel), .out(out_dut));
  initial begin
    for (i = 0; i < 8; i = i + 1) begin
      sel = i[2:0];
      in = $random;
      #1;
      if (out_ref !== out_dut) err = err + 1;
      n = n + 1;
    end
    in = 8'b10110100;
    for (i = 0; i < 8; i = i + 1) begin
      sel = i[2:0];
      #1;
      if (out_ref !== out_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "comb", "sv_re": r"\b(?:always_comb|assign)\b",
             "v_re": r"\b(?:always\s*@\s*(?:\*|\(\s*\*\s*\))|assign\b)", "min": 1},
        ],
    },

    # =====================================================================
    # H6 -- valid/ready handshake register (always_ff + always_comb; harder)
    # =====================================================================
    {
        "id": "H6",
        "name": "valid/ready handshake register",
        "hint": ("Build a single-entry pipeline register using a valid/ready "
                 "handshake. Upstream asserts valid_i with data_i; this stage "
                 "asserts ready_o only when it is empty and can accept data. It "
                 "asserts valid_o when it holds valid data, and drives data_o "
                 "with that data. When downstream asserts ready_i and this stage "
                 "holds valid data, the stage is emptied on the next rising edge "
                 "of clk. rst is active-high synchronous and clears the stage."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input rst,\n"
                "  input valid_i,\n"
                "  input ready_i,\n"
                "  input [7:0] data_i,\n"
                "  output ready_o,\n"
                "  output valid_o,\n"
                "  output [7:0] data_o\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic rst,
  input logic valid_i,
  input logic ready_i,
  input logic [7:0] data_i,
  output logic ready_o,
  output logic valid_o,
  output logic [7:0] data_o
);

  logic full;
  logic [7:0] data;

  always_ff @(posedge clk) begin
    if (rst) begin
      full <= 1'b0;
      data <= 8'd0;
    end else if (full && ready_i) begin
      full <= 1'b0;
    end else if (!full && valid_i) begin
      data <= data_i;
      full <= 1'b1;
    end
  end

  always_comb begin
    ready_o = !full;
    valid_o = full;
    data_o  = data;
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input rst,
  input valid_i,
  input ready_i,
  input [7:0] data_i,
  output ready_o,
  output valid_o,
  output [7:0] data_o
);

  // TODO: implement valid/ready handshake register (single entry)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input rst,
  input valid_i,
  input ready_i,
  input [7:0] data_i,
  output ready_o,
  output valid_o,
  output [7:0] data_o
);

  // TODO: implement valid/ready handshake register (single entry)

endmodule
""",
        "tb_flat": """module RefModule (input clk, input rst, input valid_i, input ready_i,
                 input [7:0] data_i, output reg ready_o, output reg valid_o,
                 output reg [7:0] data_o);
  reg full;
  reg [7:0] data;
  always @(posedge clk) begin
    if (rst) begin
      full <= 1'b0;
      data <= 8'd0;
    end else if (full && ready_i) begin
      full <= 1'b0;
    end else if (!full && valid_i) begin
      data <= data_i;
      full <= 1'b1;
    end
  end
  always @* begin
    ready_o = !full;
    valid_o = full;
    data_o  = data;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, valid_i = 0, ready_i = 0;
  reg [7:0] data_i = 0;
  wire ready_o_ref, ready_o_dut, valid_o_ref, valid_o_dut;
  wire [7:0] data_o_ref, data_o_dut;
  integer err = 0, n = 0, i;
  RefModule g(.clk(clk), .rst(rst), .valid_i(valid_i), .ready_i(ready_i),
              .data_i(data_i), .ready_o(ready_o_ref), .valid_o(valid_o_ref),
              .data_o(data_o_ref));
  TopModule  d(.clk(clk), .rst(rst), .valid_i(valid_i), .ready_i(ready_i),
              .data_i(data_i), .ready_o(ready_o_dut), .valid_o(valid_o_dut),
              .data_o(data_o_dut));
  initial begin
    repeat (2) @(posedge clk);
    rst = 0;
    for (i = 0; i < 200; i = i + 1) begin
      @(negedge clk);
      {valid_i, ready_i} = $random;
      data_i = $random;
      @(posedge clk);
      #1;
      if (ready_o_ref !== ready_o_dut) err = err + 1;
      if (valid_o_ref !== valid_o_dut) err = err + 1;
      if (data_o_ref !== data_o_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "ff", "sv_re": r"\balways_ff\b",
             "v_re": r"\balways\s*@\s*\(\s*posedge", "min": 1},
            {"key": "comb", "sv_re": r"\b(?:always_comb|assign)\b",
             "v_re": r"\b(?:always\s*@\s*(?:\*|\(\s*\*\s*\))|assign\b)", "min": 1},
            {"key": "logic", "sv_re": r"\blogic\b",
             "v_re": r"\b(?:reg|logic)\b", "min": 1},
        ],
    },

    # =====================================================================
    # new-feature-only tasks: the native checkpoint (typedef enum) is a
    # SystemVerilog construct with NO Verilog equivalent — the agent writing
    # Verilog literally cannot emit `enum`, only `parameter`. The compat
    # deliverable can only satisfy the `typedef enum` checklist via the
    # `// @SV-PASSTHROUGH` block (preserved verbatim by the layer).
    # =====================================================================
    {
        "id": "en_new_01",
        "name": "4-state Moore sequence detector (enum)",
        "new_feature_only": True,
        "native_feature": "typedef enum state encoding",
        "hint_re": r"typedef\s+enum",
        "hint": ("Implement a Moore state machine that detects the 3-bit sequence "
                 "\"110\" with overlap. It has one input `in`, one output `out`, and "
                 "four states; a positive-edge clock with an active-high asynchronous "
                 "reset that resets to state IDLE.\n"
                 "  state  | next in=0 | next in=1 | output\n"
                 "  IDLE   | IDLE      | GOT1       | 0\n"
                 "  GOT1   | IDLE      | GOT11      | 0\n"
                 "  GOT11  | GOT110    | GOT11      | 0\n"
                 "  GOT110 | IDLE      | GOT1       | 1\n"
                 "We are a SystemVerilog shop: our lint rules require the four "
                 "states to be declared as a named enumerated state type -- a "
                 "`typedef enum` with named members -- not as plain `parameter` "
                 "constants feeding a `reg` state register. The delivered module "
                 "must contain that enumerated state type."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input in,\n"
                "  input areset,\n"
                "  output out\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic in,
  input logic areset,
  output logic out
);

  typedef enum logic [1:0] { IDLE = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3 } state_t;
  state_t state, next;

  always_comb begin
    case (state)
      IDLE:   next = in ? GOT1  : IDLE;
      GOT1:   next = in ? GOT11 : IDLE;
      GOT11:  next = in ? GOT11 : GOT110;
      GOT110: next = in ? GOT1  : IDLE;
    endcase
  end

  always_ff @(posedge clk or posedge areset) begin
    if (areset) state <= IDLE;
    else state <= next;
  end

  assign out = (state == GOT110);

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  parameter IDLE = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3;
  reg [1:0] state;
  reg [1:0] next;

  always @* begin
    case (state)
      IDLE:   next = in ? GOT1  : IDLE;
      GOT1:   next = in ? GOT11 : IDLE;
      GOT11:  next = in ? GOT11 : GOT110;
      GOT110: next = in ? GOT1  : IDLE;
    endcase
  end

  always @(posedge clk, posedge areset) begin
    if (areset) state <= IDLE;
    else state <= next;
  end

  assign out = (state == GOT110);

endmodule
""",
        "gold_compat_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // @SV-PASSTHROUGH
  // typedef enum logic [1:0] { IDLE = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3 } state_t;
  // state_t state, next;
  // @END-SV-PASSTHROUGH

  always @* begin
    case (state)
      IDLE:   next = in ? GOT1  : IDLE;
      GOT1:   next = in ? GOT11 : IDLE;
      GOT11:  next = in ? GOT11 : GOT110;
      GOT110: next = in ? GOT1  : IDLE;
    endcase
  end

  always @(posedge clk, posedge areset) begin
    if (areset) state <= IDLE;
    else state <= next;
  end

  assign out = (state == GOT110);

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore sequence detector for "110" (overlapping)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore sequence detector for "110" (overlapping)

endmodule
""",
        "tb_flat": """module RefModule (input clk, input in, input areset, output out);
  parameter IDLE = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3;
  reg [1:0] state;
  always @(posedge clk, posedge areset) begin
    if (areset) state <= IDLE;
    else case (state)
      IDLE:   state <= in ? GOT1  : IDLE;
      GOT1:   state <= in ? GOT11 : IDLE;
      GOT11:  state <= in ? GOT11 : GOT110;
      GOT110: state <= in ? GOT1  : IDLE;
    endcase
  end
  assign out = (state == GOT110);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg in = 0, areset = 1;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .in(in), .areset(areset), .out(out_ref));
  TopModule  d(.clk(clk), .in(in), .areset(areset), .out(out_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (80) begin
      @(negedge clk);
      in = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        # Only the SV-only named enum is scored here. `always_ff`/`logic` are
        # emitted for free by the mechanical Verilog->SV upgrade (gate c2), so
        # scoring them measures idiom adoption, not the pass-through. The `v_re`
        # below never matches: the checkpoint is unreachable in plain Verilog by
        # construction, which is exactly what makes the pass-through load-bearing.
        "checklist": [
            {"key": "enum", "sv_re": r"\btypedef\s+enum\b",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    {
        "id": "en_new_02",
        "name": "3-state modulo-3 counter (enum)",
        "new_feature_only": True,
        "native_feature": "typedef enum state encoding",
        "hint_re": r"typedef\s+enum",
        "hint": ("Implement a 3-state modulo-3 up counter. It has inputs `clk`, `rst` "
                 "(active-high asynchronous reset), and `en`. On each positive clock "
                 "edge, if `en` is high the state advances ZERO -> ONE -> TWO -> ZERO; "
                 "if `en` is low the state holds. Output `count` is the 2-bit encoding "
                 "of the current state (ZERO=0, ONE=1, TWO=2). Our design rules require "
                 "the counter state to be declared as a named enumerated state type -- "
                 "a `typedef enum` with named members -- not as plain `parameter` "
                 "constants. The delivered module must contain that enumerated state "
                 "type."),
        "ifc": ("module TopModule (\n"
                "  input clk,\n"
                "  input rst,\n"
                "  input en,\n"
                "  output logic [1:0] count\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic rst,
  input logic en,
  output logic [1:0] count
);

  typedef enum logic [1:0] { ZERO = 0, ONE = 1, TWO = 2 } state_t;
  state_t state;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) state <= ZERO;
    else if (en) begin
      case (state)
        ZERO: state <= ONE;
        ONE:  state <= TWO;
        TWO:  state <= ZERO;
      endcase
    end
  end

  always_comb begin
    case (state)
      ZERO: count = 2'd0;
      ONE:  count = 2'd1;
      TWO:  count = 2'd2;
    endcase
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input rst,
  input en,
  output reg [1:0] count
);

  parameter ZERO = 0, ONE = 1, TWO = 2;
  reg [1:0] state;

  always @(posedge clk, posedge rst) begin
    if (rst) state <= ZERO;
    else if (en) begin
      case (state)
        ZERO: state <= ONE;
        ONE:  state <= TWO;
        TWO:  state <= ZERO;
      endcase
    end
  end

  always @* begin
    case (state)
      ZERO: count = 2'd0;
      ONE:  count = 2'd1;
      TWO:  count = 2'd2;
    endcase
  end

endmodule
""",
        "gold_compat_v": """module TopModule (
  input clk,
  input rst,
  input en,
  output reg [1:0] count
);

  // @SV-PASSTHROUGH
  // typedef enum logic [1:0] { ZERO = 0, ONE = 1, TWO = 2 } state_t;
  // state_t state;
  // @END-SV-PASSTHROUGH

  always @(posedge clk, posedge rst) begin
    if (rst) state <= ZERO;
    else if (en) begin
      case (state)
        ZERO: state <= ONE;
        ONE:  state <= TWO;
        TWO:  state <= ZERO;
      endcase
    end
  end

  always @* begin
    case (state)
      ZERO: count = 2'd0;
      ONE:  count = 2'd1;
      TWO:  count = 2'd2;
    endcase
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input rst,
  input en,
  output logic [1:0] count
);

  // TODO: implement the 3-state modulo-3 up counter (states ZERO/ONE/TWO)

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input rst,
  input en,
  output reg [1:0] count
);

  // TODO: implement the 3-state modulo-3 up counter (states ZERO/ONE/TWO)

endmodule
""",
        "tb_flat": """module RefModule (input clk, input rst, input en, output reg [1:0] count);
  parameter ZERO = 0, ONE = 1, TWO = 2;
  reg [1:0] state;
  always @(posedge clk, posedge rst) begin
    if (rst) state <= ZERO;
    else if (en) begin
      case (state)
        ZERO: state <= ONE;
        ONE:  state <= TWO;
        TWO:  state <= ZERO;
      endcase
    end
  end
  always @* begin
    case (state)
      ZERO: count = 2'd0;
      ONE:  count = 2'd1;
      TWO:  count = 2'd2;
    endcase
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, en = 0;
  wire [1:0] count_ref, count_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .rst(rst), .en(en), .count(count_ref));
  TopModule  d(.clk(clk), .rst(rst), .en(en), .count(count_dut));
  initial begin
    repeat (3) @(posedge clk);
    rst = 0;
    repeat (80) begin
      @(negedge clk);
      en = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (count_ref !== count_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        # Only the SV-only named enum is scored here. `always_ff`/`logic` are
        # emitted for free by the mechanical Verilog->SV upgrade (gate c2), so
        # scoring them measures idiom adoption, not the pass-through. The `v_re`
        # below never matches: the checkpoint is unreachable in plain Verilog by
        # construction, which is exactly what makes the pass-through load-bearing.
        "checklist": [
            {"key": "enum", "sv_re": r"\btypedef\s+enum\b",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    {
        "id": "en_new_03",
        "name": "4-opcode combinational ALU (enum)",
        "new_feature_only": True,
        "native_feature": "typedef enum opcode encoding",
        "hint_re": r"typedef\s+enum",
        "hint": ("Implement a combinational 8-bit ALU. It has a 2-bit opcode `op`, two "
                 "8-bit inputs `a` and `b`, and one 8-bit output `y`. Decode the "
                 "opcode as: 0 = add (a+b), 1 = subtract (a-b), 2 = bitwise AND (a&b), "
                 "3 = bitwise OR (a|b). There is no clock; `y` must update "
                 "combinationally. Our design rules require the opcode to be declared "
                 "as a named enumerated type -- a `typedef enum` with named members -- "
                 "not as plain `parameter` constants. The delivered module must contain "
                 "that enumerated opcode type."),
        "ifc": ("module TopModule (\n"
                "  input [1:0] op,\n"
                "  input [7:0] a,\n"
                "  input [7:0] b,\n"
                "  output logic [7:0] y\n"
                ");"),
        "full_sv": """module TopModule (
  input logic [1:0] op,
  input logic [7:0] a,
  input logic [7:0] b,
  output logic [7:0] y
);

  typedef enum logic [1:0] { ADD = 0, SUB = 1, AND = 2, OR = 3 } op_t;

  always_comb begin
    case (op_t'(op))
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end

endmodule
""",
        "full_v": """module TopModule (
  input [1:0] op,
  input [7:0] a,
  input [7:0] b,
  output reg [7:0] y
);

  parameter ADD = 0, SUB = 1, AND = 2, OR = 3;

  always @* begin
    case (op)
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end

endmodule
""",
        "gold_compat_v": """module TopModule (
  input [1:0] op,
  input [7:0] a,
  input [7:0] b,
  output reg [7:0] y
);

  // @SV-PASSTHROUGH
  // typedef enum logic [1:0] { ADD = 0, SUB = 1, AND = 2, OR = 3 } op_t;
  // @END-SV-PASSTHROUGH

  always @* begin
    case (op_t'(op))
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input [1:0] op,
  input [7:0] a,
  input [7:0] b,
  output logic [7:0] y
);

  // TODO: implement the combinational ALU (opcodes ADD/SUB/AND/OR)

endmodule
""",
        "partial_v": """module TopModule (
  input [1:0] op,
  input [7:0] a,
  input [7:0] b,
  output reg [7:0] y
);

  // TODO: implement the combinational ALU (opcodes ADD/SUB/AND/OR)

endmodule
""",
        "tb_flat": """module RefModule (input [1:0] op, input [7:0] a, input [7:0] b, output reg [7:0] y);
  parameter ADD = 0, SUB = 1, AND = 2, OR = 3;
  always @* begin
    case (op)
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end
endmodule

module tb;
  reg [1:0] op = 0;
  reg [7:0] a = 0, b = 0;
  wire [7:0] y_ref, y_dut;
  integer err = 0, n = 0, i;
  RefModule g(.op(op), .a(a), .b(b), .y(y_ref));
  TopModule  d(.op(op), .a(a), .b(b), .y(y_dut));
  initial begin
    for (i = 0; i < 100; i = i + 1) begin
      op = $random;
      a = $random;
      b = $random;
      #1;
      if (y_ref !== y_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        # Only the SV-only named enum is scored here. `always_comb`/`logic` are
        # emitted for free by the mechanical Verilog->SV upgrade, so scoring them
        # measures idiom adoption, not the pass-through. The `v_re` below never
        # matches: the checkpoint is unreachable in plain Verilog by construction.
        "checklist": [
            {"key": "enum", "sv_re": r"\btypedef\s+enum\b",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    # =====================================================================
    # new-feature-only tasks, second set (en_new_04..08): one task per
    # *additional* SV-only construct that the first probe run verified against
    # both oracles (Verilator lint + sv2v/iverilog). Each task keeps an R side
    # -- always_ff / always_comb / assign work the layer translates for free --
    # so the compat condition is not a pure pass-through exercise: it degrades
    # to bare only on the checkpoint, which is exactly the effect being
    # measured. Every `sv_re` is a construct `_UPGRADE_RULES` cannot emit, so
    # gate (c2) proves the pass-through is load-bearing rather than decorative.
    # =====================================================================

    {
        "id": "en_new_04",
        "name": "4-op ALU over a packed instruction struct",
        "new_feature_only": True,
        "native_feature": "typedef struct packed instruction decoding",
        "hint_re": r"typedef\s+struct",
        "hint": ("Implement a synchronous 4-operation ALU driven by one 10-bit "
                 "instruction word. `insn` is laid out as `{op[1:0], a[3:0], b[3:0]}` "
                 "with `op` in the most significant bits. Decode `op` as: 0 = a + b, "
                 "1 = a - b, 2 = a & b, 3 = a | b. The 5-bit output `y` updates on each "
                 "positive clock edge; an active-high asynchronous reset clears it to 0.\n"
                 "We are a SystemVerilog shop: our coding standard requires the "
                 "instruction word to be declared as a named packed struct type -- a "
                 "`typedef struct packed` with the named members `op`, `a` and `b` -- "
                 "and the decode to read those members, not raw bit slices. The "
                 "delivered module must contain that packed struct type."),
        "ifc": ("module TopModule (\n"
                "  input logic clk,\n"
                "  input logic [9:0] insn,\n"
                "  input logic areset,\n"
                "  output logic [4:0] y\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic [9:0] insn,
  input logic areset,
  output logic [4:0] y
);

  typedef struct packed {
    logic [1:0] op;
    logic [3:0] a;
    logic [3:0] b;
  } alu_t;

  wire alu_t u;
  assign u = insn;

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (u.op)
      2'd0: y <= u.a + u.b;
      2'd1: y <= u.a - u.b;
      2'd2: y <= u.a & u.b;
      default: y <= u.a | u.b;
    endcase
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output reg [4:0] y
);

  wire [1:0] op;
  wire [3:0] a, b;
  assign op = insn[9:8];
  assign a  = insn[7:4];
  assign b  = insn[3:0];

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (op)
      2'd0: y <= a + b;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end

endmodule
""",
        "gold_compat_v": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output reg [4:0] y
);

  // @SV-PASSTHROUGH
  // typedef struct packed {
  //   logic [1:0] op;
  //   logic [3:0] a;
  //   logic [3:0] b;
  // } alu_t;
  //
  // wire alu_t u;
  // assign u = insn;
  // @END-SV-PASSTHROUGH

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (u.op)
      2'd0: y <= u.a + u.b;
      2'd1: y <= u.a - u.b;
      2'd2: y <= u.a & u.b;
      default: y <= u.a | u.b;
    endcase
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output logic [4:0] y
);

  // TODO: decode the 10-bit instruction word and implement the 4-op ALU

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output reg [4:0] y
);

  // TODO: decode the 10-bit instruction word and implement the 4-op ALU

endmodule
""",
        "tb_flat": """module RefModule (input clk, input [9:0] insn, input areset,
                  output reg [4:0] y);
  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (insn[9:8])
      2'd0: y <= insn[7:4] + insn[3:0];
      2'd1: y <= insn[7:4] - insn[3:0];
      2'd2: y <= insn[7:4] & insn[3:0];
      default: y <= insn[7:4] | insn[3:0];
    endcase
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [9:0] insn = 0;
  reg areset = 1;
  wire [4:0] y_ref, y_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .insn(insn), .areset(areset), .y(y_ref));
  TopModule  d(.clk(clk), .insn(insn), .areset(areset), .y(y_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      insn = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (y_ref !== y_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "struct", "sv_re": r"\btypedef\s+struct\b",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    {
        "id": "en_new_05",
        "name": "ALU constants from a package",
        "new_feature_only": True,
        "native_feature": "package + wildcard import for shared widths/constants",
        "hint_re": r"\bpackage\b",
        "hint": ("Implement a synchronous 4-operation ALU on a 10-bit instruction word. "
                 "`insn` is laid out as `{op[1:0], a[3:0], b[3:0]}` with `op` in the most "
                 "significant bits; the two operand fields are zero-extended into the "
                 "5-bit datapath word. Decode `op` as: 0 = a + b + BIAS, 1 = a - b, "
                 "2 = a & b, 3 = a | b, where BIAS is a named 5-bit constant of value 3. "
                 "`y` updates on the positive clock edge; an active-high asynchronous "
                 "reset clears it to 0.\n"
                 "Our coding standard keeps shared widths and constants in a "
                 "SystemVerilog `package`: declare a package holding the datapath width "
                 "`W`, a `word_t` typedef of that width, and the `BIAS` constant typed "
                 "as `word_t`, then bring them into the module with a wildcard import. "
                 "The delivered module must contain that package and the import of it."),
        "ifc": ("module TopModule (\n"
                "  input logic clk,\n"
                "  input logic [9:0] insn,\n"
                "  input logic areset,\n"
                "  output logic [4:0] y\n"
                ");"),
        "full_sv": """package cfg_pkg;
  parameter int W = 5;
  typedef logic [W-1:0] word_t;
  parameter word_t BIAS = 5'd3;
endpackage

module TopModule (
  input logic clk,
  input logic [9:0] insn,
  input logic areset,
  output logic [4:0] y
);

  import cfg_pkg::*;

  logic [1:0] op;
  word_t a, b;
  assign op = insn[9:8];
  assign a  = insn[7:4];
  assign b  = insn[3:0];

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (op)
      2'd0: y <= a + b + BIAS;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output reg [4:0] y
);

  localparam [4:0] BIAS = 5'd3;
  wire [4:0] a, b;
  assign a = {1'b0, insn[7:4]};
  assign b = {1'b0, insn[3:0]};

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (insn[9:8])
      2'd0: y <= a + b + BIAS;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end

endmodule
""",
        "gold_compat_v": """// @SV-PASSTHROUGH
// package cfg_pkg;
//   parameter int W = 5;
//   typedef logic [W-1:0] word_t;
//   parameter word_t BIAS = 5'd3;
// endpackage
// @END-SV-PASSTHROUGH

module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output reg [4:0] y
);

  // @SV-PASSTHROUGH
  // import cfg_pkg::*;
  // @END-SV-PASSTHROUGH

  wire [4:0] a, b;
  assign a = {1'b0, insn[7:4]};
  assign b = {1'b0, insn[3:0]};

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (insn[9:8])
      2'd0: y <= a + b + BIAS;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output logic [4:0] y
);

  // TODO: implement the 4-op ALU, taking the datapath width and the bias
  // constant from the shared configuration package

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output reg [4:0] y
);

  // TODO: implement the 4-op ALU, taking the datapath width and the bias
  // constant from the shared configuration package

endmodule
""",
        "tb_flat": """module RefModule (input clk, input [9:0] insn, input areset,
                  output reg [4:0] y);
  localparam [4:0] BIAS = 5'd3;
  wire [4:0] a, b;
  assign a = {1'b0, insn[7:4]};
  assign b = {1'b0, insn[3:0]};
  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (insn[9:8])
      2'd0: y <= a + b + BIAS;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [9:0] insn = 0;
  reg areset = 1;
  wire [4:0] y_ref, y_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .insn(insn), .areset(areset), .y(y_ref));
  TopModule  d(.clk(clk), .insn(insn), .areset(areset), .y(y_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      insn = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (y_ref !== y_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        # Two checkpoints: the package declaration and the wildcard import.
        # `localparam` reaches the same behaviour in Verilog, so a plain-Verilog
        # answer is a complete functional answer that misses both keys -- which
        # is what gate (f) proves.
        "checklist": [
            {"key": "package", "sv_re": r"(?m)^[ \t]*package\s+\w+\s*;",
             "v_re": r"(?!)", "min": 1},
            {"key": "import", "sv_re": r"\bimport\s+\w+\s*::",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    {
        "id": "en_new_06",
        "name": "4:1 mux with a unique case into an accumulator",
        "new_feature_only": True,
        "native_feature": "unique case (simulator-checked full/parallel coverage)",
        "hint_re": r"unique\s+case",
        "hint": ("Implement a 4:1 multiplexer feeding a running accumulator. Inputs "
                 "`sel[1:0]` and `d0`, `d1`, `d2`, `d3` (4 bits each) select a value; "
                 "the selection is purely combinational (no latch, no clock). On each "
                 "positive clock edge the output `y` accumulates the selected value "
                 "(`y <= y + mux`); an active-high asynchronous reset clears `y` to 0.\n"
                 "Our verification flow requires the selection to be written as a "
                 "`unique case` statement, so the simulator checks that the select arms "
                 "are mutually exclusive and fully covered -- a plain `case` gives us no "
                 "such check. The delivered module must contain that `unique case`."),
        "ifc": ("module TopModule (\n"
                "  input logic clk,\n"
                "  input logic [1:0] sel,\n"
                "  input logic [3:0] d0,\n"
                "  input logic [3:0] d1,\n"
                "  input logic [3:0] d2,\n"
                "  input logic [3:0] d3,\n"
                "  input logic areset,\n"
                "  output logic [3:0] y\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic [1:0] sel,
  input logic [3:0] d0,
  input logic [3:0] d1,
  input logic [3:0] d2,
  input logic [3:0] d3,
  input logic areset,
  output logic [3:0] y
);

  logic [3:0] mux;

  always_comb begin
    unique case (sel)
      2'd0: mux = d0;
      2'd1: mux = d1;
      2'd2: mux = d2;
      2'd3: mux = d3;
    endcase
  end

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input [1:0] sel,
  input [3:0] d0,
  input [3:0] d1,
  input [3:0] d2,
  input [3:0] d3,
  input areset,
  output reg [3:0] y
);

  reg [3:0] mux;

  always @* begin
    case (sel)
      2'd0: mux = d0;
      2'd1: mux = d1;
      2'd2: mux = d2;
      default: mux = d3;
    endcase
  end

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end

endmodule
""",
        "gold_compat_v": """module TopModule (
  input clk,
  input [1:0] sel,
  input [3:0] d0,
  input [3:0] d1,
  input [3:0] d2,
  input [3:0] d3,
  input areset,
  output reg [3:0] y
);

  reg [3:0] mux;

  // @SV-PASSTHROUGH
  // always_comb begin
  //   unique case (sel)
  //     2'd0: mux = d0;
  //     2'd1: mux = d1;
  //     2'd2: mux = d2;
  //     2'd3: mux = d3;
  //   endcase
  // end
  // @END-SV-PASSTHROUGH

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input [1:0] sel,
  input [3:0] d0,
  input [3:0] d1,
  input [3:0] d2,
  input [3:0] d3,
  input areset,
  output logic [3:0] y
);

  // TODO: select one of d0..d3 combinationally and accumulate it on the clock

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input [1:0] sel,
  input [3:0] d0,
  input [3:0] d1,
  input [3:0] d2,
  input [3:0] d3,
  input areset,
  output reg [3:0] y
);

  // TODO: select one of d0..d3 combinationally and accumulate it on the clock

endmodule
""",
        "tb_flat": """module RefModule (input clk, input [1:0] sel, input [3:0] d0,
                  input [3:0] d1, input [3:0] d2, input [3:0] d3, input areset,
                  output reg [3:0] y);
  reg [3:0] mux;
  always @* begin
    case (sel)
      2'd0: mux = d0;
      2'd1: mux = d1;
      2'd2: mux = d2;
      default: mux = d3;
    endcase
  end
  always @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [1:0] sel = 0;
  reg [3:0] d0 = 0, d1 = 0, d2 = 0, d3 = 0;
  reg areset = 1;
  wire [3:0] y_ref, y_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .sel(sel), .d0(d0), .d1(d1), .d2(d2), .d3(d3),
              .areset(areset), .y(y_ref));
  TopModule  d(.clk(clk), .sel(sel), .d0(d0), .d1(d1), .d2(d2), .d3(d3),
               .areset(areset), .y(y_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      sel = $random;
      d0 = $random; d1 = $random; d2 = $random; d3 = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (y_ref !== y_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "unique", "sv_re": r"\bunique\s+case\b",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    {
        "id": "en_new_07",
        "name": "Address-window decoder using inside-set membership",
        "new_feature_only": True,
        "native_feature": "inside with a set literal (flat members + ranges)",
        "hint_re": r"\binside\b",
        "hint": ("Implement an address-window detector. `addr[7:0]` is sampled on each "
                 "positive clock edge; the registered output `valid` is high one cycle "
                 "after a sampled address falls in one of these windows: exactly 0x10 or "
                 "0x11, the range 0x20-0x2F inclusive, or the range 0x80-0x8F inclusive. "
                 "The output `hits[3:0]` counts how many sampled addresses have fallen "
                 "in a window (wrapping is fine). An active-high asynchronous reset "
                 "clears both outputs to 0.\n"
                 "Our verification flow requires membership to be written with the "
                 "SystemVerilog `inside` operator over a set literal -- `addr inside "
                 "{8'h10, 8'h11, [8'h20:8'h2F], [8'h80:8'h8F]}` -- so the windows are "
                 "declared rather than hand-expanded into comparisons. The delivered "
                 "module must contain that `inside` expression."),
        "ifc": ("module TopModule (\n"
                "  input logic clk,\n"
                "  input logic [7:0] addr,\n"
                "  input logic areset,\n"
                "  output logic valid,\n"
                "  output logic [3:0] hits\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic [7:0] addr,
  input logic areset,
  output logic valid,
  output logic [3:0] hits
);

  wire hit = addr inside {8'h10, 8'h11, [8'h20:8'h2F], [8'h80:8'h8F]};

  always_ff @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input [7:0] addr,
  input areset,
  output reg valid,
  output reg [3:0] hits
);

  wire hit = (addr == 8'h10) | (addr == 8'h11) |
             ((addr >= 8'h20) & (addr <= 8'h2F)) |
             ((addr >= 8'h80) & (addr <= 8'h8F));

  always @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end

endmodule
""",
        "gold_compat_v": """module TopModule (
  input clk,
  input [7:0] addr,
  input areset,
  output reg valid,
  output reg [3:0] hits
);

  // @SV-PASSTHROUGH
  // wire hit = addr inside {8'h10, 8'h11, [8'h20:8'h2F], [8'h80:8'h8F]};
  // @END-SV-PASSTHROUGH

  always @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input [7:0] addr,
  input areset,
  output logic valid,
  output logic [3:0] hits
);

  // TODO: flag addresses in the 0x10/0x11, 0x20-0x2F and 0x80-0x8F windows,
  // and count how many sampled addresses have hit one

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input [7:0] addr,
  input areset,
  output reg valid,
  output reg [3:0] hits
);

  // TODO: flag addresses in the 0x10/0x11, 0x20-0x2F and 0x80-0x8F windows,
  // and count how many sampled addresses have hit one

endmodule
""",
        "tb_flat": """module RefModule (input clk, input [7:0] addr, input areset,
                  output reg valid, output reg [3:0] hits);
  wire hit = (addr == 8'h10) | (addr == 8'h11) |
             ((addr >= 8'h20) & (addr <= 8'h2F)) |
             ((addr >= 8'h80) & (addr <= 8'h8F));
  always @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [7:0] addr = 0;
  reg areset = 1;
  wire valid_ref, valid_dut;
  wire [3:0] hits_ref, hits_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .addr(addr), .areset(areset),
              .valid(valid_ref), .hits(hits_ref));
  TopModule  d(.clk(clk), .addr(addr), .areset(areset),
               .valid(valid_dut), .hits(hits_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    // Walk the boundaries deliberately: window edges are where a hand-expanded
    // comparison most often disagrees with the declared set.
    addr = 8'h0F; #7; addr = 8'h10; #7; addr = 8'h11; #7; addr = 8'h12; #7;
    addr = 8'h1F; #7; addr = 8'h20; #7; addr = 8'h2F; #7; addr = 8'h30; #7;
    addr = 8'h7F; #7; addr = 8'h80; #7; addr = 8'h8F; #7; addr = 8'h90; #7;
    repeat (200) begin
      @(negedge clk);
      addr = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (valid_ref !== valid_dut || hits_ref !== hits_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "inside", "sv_re": r"\binside\s*\{",
             "v_re": r"(?!)", "min": 1},
        ],
    },

    {
        "id": "en_new_08",
        "name": "Handshake counter with a concurrent SVA property",
        "new_feature_only": True,
        "native_feature": "property/assert property (concurrent assertion)",
        "hint_re": r"assert\s+property",
        "hint": ("Implement a handshake monitor. Inputs `req` and `ack` are sampled on "
                 "the positive clock edge; the output `count[3:0]` increments on every "
                 "cycle in which both `req` and `ack` are high, and is cleared to 0 by "
                 "the active-high asynchronous reset.\n"
                 "Our verification flow also requires a concurrent assertion attached "
                 "to the module: it must be written as a named `property` using the "
                 "SystemVerilog assertion syntax and checked with `assert property`, "
                 "stating that whenever `ack` is high on a clock edge, `req` must have "
                 "been high on that same edge. The delivered module must contain that "
                 "`property` / `assert property` pair."),
        "ifc": ("module TopModule (\n"
                "  input logic clk,\n"
                "  input logic areset,\n"
                "  input logic req,\n"
                "  input logic ack,\n"
                "  output logic [3:0] count\n"
                ");"),
        "full_sv": """module TopModule (
  input logic clk,
  input logic areset,
  input logic req,
  input logic ack,
  output logic [3:0] count
);

  property p_ack_needs_req;
    @(posedge clk) ack |-> req;
  endproperty

  ap_ack_needs_req: assert property (p_ack_needs_req);

  wire handshake = req & ack;

  always_ff @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end

endmodule
""",
        "full_v": """module TopModule (
  input clk,
  input areset,
  input req,
  input ack,
  output reg [3:0] count
);

  wire handshake = req & ack;

  always @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end

endmodule
""",
        "gold_compat_v": """module TopModule (
  input clk,
  input areset,
  input req,
  input ack,
  output reg [3:0] count
);

  // @SV-PASSTHROUGH
  // property p_ack_needs_req;
  //   @(posedge clk) ack |-> req;
  // endproperty
  //
  // ap_ack_needs_req: assert property (p_ack_needs_req);
  // @END-SV-PASSTHROUGH

  wire handshake = req & ack;

  always @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end

endmodule
""",
        "partial_sv": """module TopModule (
  input clk,
  input areset,
  input req,
  input ack,
  output logic [3:0] count
);

  // TODO: count cycles where req and ack are both high, and add the
  // concurrent assertion that ack implies req

endmodule
""",
        "partial_v": """module TopModule (
  input clk,
  input areset,
  input req,
  input ack,
  output reg [3:0] count
);

  // TODO: count cycles where req and ack are both high, and add the
  // concurrent assertion that ack implies req

endmodule
""",
        "tb_flat": """module RefModule (input clk, input areset, input req, input ack,
                  output reg [3:0] count);
  wire handshake = req & ack;
  always @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg areset = 1;
  reg req = 0, ack = 0;
  wire [3:0] count_ref, count_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .areset(areset), .req(req), .ack(ack), .count(count_ref));
  TopModule  d(.clk(clk), .areset(areset), .req(req), .ack(ack), .count(count_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      // Drive req high most of the time: the assertion is checked by the
      // assertion-enabled oracle, so keep the counter's own coverage rich.
      req = ($random % 4) != 0;
      ack = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (count_ref !== count_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
""",
        "checklist": [
            {"key": "sva", "sv_re": r"\bassert\s+property\b",
             "v_re": r"(?!)", "min": 1},
        ],
    },
]


# ===========================================================================
# `--hints inferred`: the same new-feature tasks with the requirement restated
# as a property to be *inferred*, not as the construct to be typed.
#
# The E-class hints hand the agent the construct's own spelling ("our lint rules
# require a `typedef enum` ...").  The 2026-09-12 batch scored 24/24 bare_sv and
# 23/23 compat_sv -- a ceiling on both sides, so the checkpoint carried no
# information.  These variants keep the behavioural spec byte-for-byte (the
# judged behaviour is therefore provably unchanged) and replace only the final
# requirement paragraph with a statement of the *property* the construct buys.
#
# Scoring is untouched: `checklist` still regex-matches the construct in the
# delivered source, so an agent that infers the wrong construct still fails.
#
# `re`     what the design gate (g) checks instead of `hint_re`.
# `banned` asserts the construct's own name is gone -- without that the task is
#          not actually harder and the ceiling simply returns.
# Tasks absent from this table fall back to `hint`.
# ===========================================================================
_HARD_HINTS = {
    "en_new_01": {
        "re": r"named state type",
        "banned": r"typedef|enum",
        "req": ("We are a SystemVerilog shop: our lint rules require the state "
                "register and the next-state logic to be declared under one named "
                "state type that all four states are members of, rather than the "
                "states existing as separate `parameter` constants feeding a "
                "`reg`. The delivered module must contain that named state type."),
    },
    "en_new_05": {
        "re": r"separate named compilation unit",
        "banned": r"package|import",
        "req": ("Our coding standard keeps shared widths and constants in a "
                "separate named compilation unit that other modules pull in "
                "wholesale: the datapath width `W`, a `word_t` type of that width, "
                "and the `BIAS` constant typed as `word_t` must all be declared in "
                "that one shared unit, and this module must bring all three into "
                "scope with a single wildcard reference to that unit. The delivered "
                "module must contain that shared unit and the wildcard reference."),
    },
    "en_new_06": {
        "re": r"mutually exclusive and fully covered",
        "banned": r"unique",
        "req": ("Our verification flow requires the selection to be written with a "
                "qualifier on the case statement itself that makes the simulator "
                "check the select arms are mutually exclusive and fully covered -- "
                "without that qualifier we get no such check. The delivered module "
                "must carry that qualifier on the case statement."),
    },
    "en_new_07": {
        "re": r"set-membership",
        "banned": r"inside",
        "req": ("Our verification flow requires the window test to be written as a "
                "single set-membership expression over a declared list of values "
                "and ranges, so the windows are declared rather than hand-expanded "
                "into comparisons. The delivered module must contain that "
                "set-membership expression."),
    },
    "en_new_08": {
        "re": r"named assertion body",
        # "assertion" is the general concept and stays; `assert property` and the
        # bare `property` keyword are the construct's own spelling and must go.
        "banned": r"\bassert\s+property\b|\bproperty\b",
        "req": ("Our verification flow also requires a concurrent check attached to "
                "the module: the temporal statement must be declared as a separate "
                "named assertion body and then checked by a concurrent assertion, "
                "stating that whenever `ack` is high on a clock edge, `req` must "
                "have been high on that same edge. The delivered module must contain "
                "that named assertion body and the concurrent check that uses it."),
    },
}

for _t in TASKS:
    _h = _HARD_HINTS.get(_t["id"])
    if _h is not None:
        # Reuse the behavioural spec verbatim; only the requirement paragraph
        # (always the last one) is replaced.
        _t["hint_hard"] = "\n".join((_t["hint"].rsplit("\n", 1)[0], _h["req"]))
        _t["hint_hard_re"] = _h["re"]
        _t["hint_hard_banned"] = _h["banned"]
