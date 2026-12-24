module TopModule (
  input logic clk,
  input logic [9:0] insn,
  input logic areset,
  output logic [4:0] y
);

  typedef struct packed {
    logic [1:0] op;
    logic [3:0] a;
    logic [3:0] b;
  } alu_t;

  wire alu_t u;
  assign u = insn;

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (u.op)
      2'd0: y <= u.a + u.b;
      2'd1: y <= u.a - u.b;
      2'd2: y <= u.a & u.b;
      default: y <= u.a | u.b;
    endcase
  end

endmodule
