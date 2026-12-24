`timescale 1ns/1ps
module RefModule (input [254:0] in, output reg [7:0] out);
  integer i;
  always @* begin
    out = 0;
    for (i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end
endmodule

module tb;
  reg [254:0] in = 255'd0;
  wire [7:0] out_ref, out_dut;
  integer err = 0, n = 0, i;
  RefModule g(.in(in), .out(out_ref));
  TopModule  d(.in(in), .out(out_dut));
  initial begin
    for (i = 0; i < 40; i = i + 1) begin
      in = {in[222:0], $random};
      #1;
      n = n + 1;
      if (out_ref !== out_dut) err = err + 1;
    end
    in = {255{1'b1}};
    #1;
    n = n + 1;
    if (out_ref !== out_dut) err = err + 1;
    in = 255'd0;
    #1;
    n = n + 1;
    if (out_ref !== out_dut) err = err + 1;
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
