module TopModule (
  input logic clk,
  input logic in,
  input logic areset,
  output logic out
);

  typedef enum logic [1:0] { IDLE = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3 } state_t;
  state_t state, next;

  always_comb begin
    case (state)
      IDLE:   next = in ? GOT1  : IDLE;
      GOT1:   next = in ? GOT11 : IDLE;
      GOT11:  next = in ? GOT11 : GOT110;
      GOT110: next = in ? GOT1  : IDLE;
    endcase
  end

  always_ff @(posedge clk or posedge areset) begin
    if (areset) state <= IDLE;
    else state <= next;
  end

  assign out = (state == GOT110);

endmodule
