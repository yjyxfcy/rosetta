module TopModule (
  input clk,
  input rst,
  input a,
  input b,
  input cin,
  output reg [3:0] q,
  output reg sum,
  output reg cout
);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else q <= (q == 4'd9) ? 4'd0 : q + 4'd1;

  always @* begin
    {cout, sum} = a + b + cin;
  end
endmodule
