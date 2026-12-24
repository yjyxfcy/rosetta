`timescale 1ns/1ps
module RefModule (input clk, input reset, output reg [31:0] q);
  reg [31:0] q_next;
  always @(q) begin
    q_next = q[31:1];
    q_next[31] = q[0];
    q_next[21] ^= q[0];
    q_next[1]  ^= q[0];
    q_next[0]  ^= q[0];
  end
  always @(posedge clk) begin
    if (reset) q <= 32'h1;
    else q <= q_next;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg reset = 1;
  wire [31:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .reset(reset), .q(q_ref));
  TopModule  d(.clk(clk), .reset(reset), .q(q_dut));
  initial begin
    repeat (2) @(posedge clk);
    reset = 0;
    repeat (100) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
