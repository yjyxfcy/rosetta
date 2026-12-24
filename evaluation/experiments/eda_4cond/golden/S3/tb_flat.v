`timescale 1ns/1ps
module RefModule (input clk, input [7:0] d, output reg [7:0] q);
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
