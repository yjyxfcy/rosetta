`timescale 1ns/1ps
module RefModule (input in, input [1:0] state,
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
