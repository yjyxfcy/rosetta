module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output logic [4:0] y
);

  wire [1:0] op;
  wire [3:0] a, b;
  assign op = insn[9:8];
  assign a  = insn[7:4];
  assign b  = insn[3:0];

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (op)
      2'd0: y <= a + b;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end

endmodule