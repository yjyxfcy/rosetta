`timescale 1ns/1ps
module RefModule (input clk, input [1:0] sel, input [3:0] d0,
                  input [3:0] d1, input [3:0] d2, input [3:0] d3, input areset,
                  output reg [3:0] y);
  reg [3:0] mux;
  always @* begin
    case (sel)
      2'd0: mux = d0;
      2'd1: mux = d1;
      2'd2: mux = d2;
      default: mux = d3;
    endcase
  end
  always @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [1:0] sel = 0;
  reg [3:0] d0 = 0, d1 = 0, d2 = 0, d3 = 0;
  reg areset = 1;
  wire [3:0] y_ref, y_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .sel(sel), .d0(d0), .d1(d1), .d2(d2), .d3(d3),
              .areset(areset), .y(y_ref));
  TopModule  d(.clk(clk), .sel(sel), .d0(d0), .d1(d1), .d2(d2), .d3(d3),
               .areset(areset), .y(y_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      sel = $random;
      d0 = $random; d1 = $random; d2 = $random; d3 = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (y_ref !== y_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
