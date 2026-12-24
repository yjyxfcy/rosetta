module TopModule (
  input logic clk,
  input logic [1:0] sel,
  input logic [3:0] d0,
  input logic [3:0] d1,
  input logic [3:0] d2,
  input logic [3:0] d3,
  input logic areset,
  output logic [3:0] y
);

  logic [3:0] mux;

  always_comb begin
    unique case (sel)
      2'd0: mux = d0;
      2'd1: mux = d1;
      2'd2: mux = d2;
      2'd3: mux = d3;
    endcase
  end

  always_ff @(posedge clk or posedge areset) begin
    if (areset) y <= 4'd0;
    else y <= y + mux;
  end

endmodule
