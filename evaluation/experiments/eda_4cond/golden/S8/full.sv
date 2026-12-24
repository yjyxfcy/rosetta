module TopModule (
  input logic in,
  input logic [1:0] state,
  output logic [1:0] next_state,
  output logic out
);

  typedef enum logic [1:0] { A = 0, B = 1, C = 2, D = 3 } state_t;

  always_comb begin
    case (state_t'(state))
      A: next_state = in ? B : A;
      B: next_state = in ? B : C;
      C: next_state = in ? D : A;
      D: next_state = in ? B : C;
    endcase
  end

  assign out = (state == 2'd3);

endmodule
