module TopModule (
  input [1:0] op,
  input [7:0] a,
  input [7:0] b,
  output logic [7:0] y
);

  parameter ADD = 0, SUB = 1, AND = 2, OR = 3;

  always_comb begin
    case (op)
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end

endmodule