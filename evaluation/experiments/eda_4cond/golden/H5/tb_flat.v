`timescale 1ns/1ps
module RefModule (input [7:0] in, input [2:0] sel, output reg [7:0] out);
  always @* out = (in >> sel) | (in << (8 - sel));
endmodule

module tb;
  reg [7:0] in;
  reg [2:0] sel;
  wire [7:0] out_ref, out_dut;
  integer err = 0, n = 0, i;
  RefModule g(.in(in), .sel(sel), .out(out_ref));
  TopModule  d(.in(in), .sel(sel), .out(out_dut));
  initial begin
    for (i = 0; i < 8; i = i + 1) begin
      sel = i[2:0];
      in = $random;
      #1;
      if (out_ref !== out_dut) err = err + 1;
      n = n + 1;
    end
    in = 8'b10110100;
    for (i = 0; i < 8; i = i + 1) begin
      sel = i[2:0];
      #1;
      if (out_ref !== out_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
