`timescale 1ns/1ps
module RefModule (input clk, input load, input [511:0] data,
                 output reg [511:0] q);
  always @(posedge clk) begin
    if (load) q <= data;
    else q <= q[511:1] ^ {q[510:0], 1'b0};
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg load = 1;
  reg [511:0] data = 512'd0;
  wire [511:0] q_ref, q_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .load(load), .data(data), .q(q_ref));
  TopModule  d(.clk(clk), .load(load), .data(data), .q(q_dut));
  initial begin
    data = 512'd0;
    data[0] = 1;
    data[511] = 1;
    @(posedge clk);
    load = 0;
    repeat (50) begin
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (q_ref !== q_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
