module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  parameter A = 0, B = 1, C = 2, D = 3;
  logic [1:0] state;
  logic [1:0] next;

  always_comb begin
    case (state)
      A: next = in ? B : A;
      B: next = in ? B : C;
      C: next = in ? D : A;
      D: next = in ? B : C;
    endcase
  end

  always_ff @(posedge clk, posedge areset) begin
    if (areset) state <= A;
    else state <= next;
  end

  assign out = (state == D);

endmodule