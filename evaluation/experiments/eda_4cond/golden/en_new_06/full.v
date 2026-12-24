module TopModule (
  input clk,
  input [1:0] sel,
  input [3:0] d0,
  input [3:0] d1,
  input [3:0] d2,
  input [3:0] d3,
  input areset,
  output reg [3:0] y
);

  reg [3:0] mux;

  always @* begin
    case (sel)
      2'd0: mux = d0;
      2'd1: mux = d1;
      2'd2: mux = d2;
      default: mux = d3;
    endcase
  end

  always @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end

endmodule
