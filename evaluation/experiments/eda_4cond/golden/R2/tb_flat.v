`timescale 1ns/1ps
module RefModule (input a, input b, output out);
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
