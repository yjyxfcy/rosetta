module TopModule (
  input clk,
  input we,
  input [2:0] addr,
  input [7:0] wdata,
  output reg [7:0] rdata
);
  reg [7:0] mem [0:7];
  always @(posedge clk)
    if (we) mem[addr] <= wdata;
  always @*
    rdata = mem[addr];
endmodule
