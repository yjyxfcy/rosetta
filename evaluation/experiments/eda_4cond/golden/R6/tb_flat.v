`timescale 1ns/1ps
module RefModule (input clk, input reset, output reg [3:0] q);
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
