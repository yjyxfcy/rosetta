module TopModule (
  input logic clk,
  input logic reset,
  output logic [7:0] q
);

  logic [7:0] bin;

  always_ff @(posedge clk) begin
    if (reset) bin <= 8'd0;
    else bin <= bin + 8'd1;
  end

  always_comb q = bin ^ (bin >> 1);

endmodule
