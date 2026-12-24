`timescale 1ns/1ps
module RefModule (input clk, input [9:0] insn, input areset,
                  output reg [4:0] y);
  always @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (insn[9:8])
      2'd0: y <= insn[7:4] + insn[3:0];
      2'd1: y <= insn[7:4] - insn[3:0];
      2'd2: y <= insn[7:4] & insn[3:0];
      default: y <= insn[7:4] | insn[3:0];
    endcase
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [9:0] insn = 0;
  reg areset = 1;
  wire [4:0] y_ref, y_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .insn(insn), .areset(areset), .y(y_ref));
  TopModule  d(.clk(clk), .insn(insn), .areset(areset), .y(y_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      insn = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (y_ref !== y_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
