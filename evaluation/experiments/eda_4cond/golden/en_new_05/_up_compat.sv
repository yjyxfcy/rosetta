package cfg_pkg;
  parameter int W = 5;
  typedef logic [W-1:0] word_t;
  parameter word_t BIAS = 5'd3;
endpackage

module TopModule (
  input clk,
  input [9:0] insn,
  input areset,
  output logic [4:0] y
);

  import cfg_pkg::*;

  wire [4:0] a, b;
  assign a = {1'b0, insn[7:4]};
  assign b = {1'b0, insn[3:0]};

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 5'd0;
    else case (insn[9:8])
      2'd0: y <= a + b + BIAS;
      2'd1: y <= a - b;
      2'd2: y <= a & b;
      default: y <= a | b;
    endcase
  end

endmodule