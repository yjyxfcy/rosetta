module TopModule (
  input wire clk,
  input wire rst,
  output reg [7:0] data,
  output reg valid
);
  always @(posedge clk)
    if (rst) data <= 8'd0;
    else data <= data + 8'd1;
  always @*
    valid = (data != 8'hFF);
endmodule
