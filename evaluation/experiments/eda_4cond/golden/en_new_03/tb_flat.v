`timescale 1ns/1ps
module RefModule (input [1:0] op, input [7:0] a, input [7:0] b, output reg [7:0] y);
  parameter ADD = 0, SUB = 1, AND = 2, OR = 3;
  always @* begin
    case (op)
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end
endmodule

module tb;
  reg [1:0] op = 0;
  reg [7:0] a = 0, b = 0;
  wire [7:0] y_ref, y_dut;
  integer err = 0, n = 0, i;
  RefModule g(.op(op), .a(a), .b(b), .y(y_ref));
  TopModule  d(.op(op), .a(a), .b(b), .y(y_dut));
  initial begin
    for (i = 0; i < 100; i = i + 1) begin
      op = $random;
      a = $random;
      b = $random;
      #1;
      if (y_ref !== y_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
