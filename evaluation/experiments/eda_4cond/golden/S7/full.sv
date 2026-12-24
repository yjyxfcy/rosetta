module TopModule (
  input logic clk,
  input logic in,
  input logic areset,
  output logic out
);

  typedef enum logic [1:0] { A = 0, B = 1, C = 2, D = 3 } state_t;
  state_t state, next;

  always_comb begin
    case (state)
      A: next = in ? B : A;
      B: next = in ? B : C;
      C: next = in ? D : A;
      D: next = in ? B : C;
    endcase
  end

  always_ff @(posedge clk or posedge areset) begin
    if (areset) state <= A;
    else state <= next;
  end

  assign out = (state == D);

endmodule
