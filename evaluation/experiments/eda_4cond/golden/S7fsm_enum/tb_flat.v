`timescale 1ns/1ps
module RefModule (input clk, input in, input areset, output out);
  parameter A = 0, B = 1, C = 2, D = 3;
  reg [1:0] state;
  always @(posedge clk, posedge areset) begin
    if (areset) state <= A;
    else case (state)
      A: state <= in ? B : A;
      B: state <= in ? B : C;
      C: state <= in ? D : A;
      D: state <= in ? B : C;
    endcase
  end
  assign out = (state == D);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg in = 0, areset = 1;
  wire out_ref, out_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .in(in), .areset(areset), .out(out_ref));
  TopModule  d(.clk(clk), .in(in), .areset(areset), .out(out_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (80) begin
      @(negedge clk);
      in = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
