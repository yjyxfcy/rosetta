module TopModule (
  input logic clk,
  input logic rst,
  input logic en,
  output logic [1:0] count
);

  typedef enum logic [1:0] { ZERO = 0, ONE = 1, TWO = 2 } state_t;
  state_t state;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) state <= ZERO;
    else if (en) begin
      case (state)
        ZERO: state <= ONE;
        ONE:  state <= TWO;
        TWO:  state <= ZERO;
      endcase
    end
  end

  always_comb begin
    case (state)
      ZERO: count = 2'd0;
      ONE:  count = 2'd1;
      TWO:  count = 2'd2;
    endcase
  end

endmodule
