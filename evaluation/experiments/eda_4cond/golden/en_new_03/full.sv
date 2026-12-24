module TopModule (
  input logic [1:0] op,
  input logic [7:0] a,
  input logic [7:0] b,
  output logic [7:0] y
);

  typedef enum logic [1:0] { ADD = 0, SUB = 1, AND = 2, OR = 3 } op_t;

  always_comb begin
    case (op_t'(op))
      ADD: y = a + b;
      SUB: y = a - b;
      AND: y = a & b;
      OR:  y = a | b;
    endcase
  end

endmodule
