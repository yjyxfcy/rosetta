module TopModule (
  input clk,
  input rst,
  output logic [3:0] q
);
  always_ff @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= q + 4'd1;
endmodule