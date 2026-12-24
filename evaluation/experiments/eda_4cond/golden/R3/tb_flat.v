`timescale 1ns/1ps
module RefModule (input a, input b, input sel, output out);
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
