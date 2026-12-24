`timescale 1ns/1ps
module RefModule (input a, input b, input sel_b1, input sel_b2,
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
