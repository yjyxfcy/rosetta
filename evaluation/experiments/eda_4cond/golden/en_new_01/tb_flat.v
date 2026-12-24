`timescale 1ns/1ps
module RefModule (input clk, input in, input areset, output out);
  parameter IDLE = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3;
  reg [1:0] state;
  always @(posedge clk, posedge areset) begin
    if (areset) state <= IDLE;
    else case (state)
      IDLE:   state <= in ? GOT1  : IDLE;
      GOT1:   state <= in ? GOT11 : IDLE;
      GOT11:  state <= in ? GOT11 : GOT110;
      GOT110: state <= in ? GOT1  : IDLE;
    endcase
  end
  assign out = (state == GOT110);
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
