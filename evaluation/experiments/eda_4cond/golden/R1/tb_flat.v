`timescale 1ns/1ps
module RefModule (input in, output out);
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
