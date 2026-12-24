`timescale 1ns/1ps
module RefModule (input [7:0] in, output reg [2:0] out, output reg valid);
  integer i;
  always @* begin
    out = 3'd0;
    valid = 1'b0;
    for (i = 0; i < 8; i = i + 1)
      if (in[i]) begin
        out = i[2:0];
        valid = 1'b1;
      end
  end
endmodule

module tb;
  reg [7:0] in;
  wire [2:0] out_ref, out_dut;
  wire valid_ref, valid_dut;
  integer err = 0, n = 0;
  RefModule g(.in(in), .out(out_ref), .valid(valid_ref));
  TopModule  d(.in(in), .out(out_dut), .valid(valid_dut));
  initial begin
    for (n = 0; n < 256; n = n + 1) begin
      in = n[7:0];
      #1;
      if (out_ref !== out_dut) err = err + 1;
      if (valid_ref !== valid_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
