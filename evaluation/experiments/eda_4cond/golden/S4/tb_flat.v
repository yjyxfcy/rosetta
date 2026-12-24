`timescale 1ns/1ps
module RefModule (input clk, input reset, output reg [3:0] q);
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
