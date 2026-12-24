`timescale 1ns/1ps
module RefModule (input clk, input rst, output reg [3:0] q);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= q + 4'd1;
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1;
  wire [3:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .rst(rst), .q(q_ref));
  TopModule  d(.clk(clk), .rst(rst), .q(q_dut));
  initial begin
    repeat (3) @(posedge clk);
    rst = 0;
    repeat (64) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
