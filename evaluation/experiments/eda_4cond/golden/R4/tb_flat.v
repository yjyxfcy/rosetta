`timescale 1ns/1ps
module RefModule (input a, input b, input cin, output cout, output sum);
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
