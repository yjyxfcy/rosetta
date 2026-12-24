`timescale 1ns/1ps
module RefModule (input clk, input rst, input a, input b, input cin,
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
