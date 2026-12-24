Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a register bank with 8 registers of 8 bits each. On each rising edge of clk, when we is high, write wdata into the register selected by addr. rdata continuously reflects the register selected by addr.

module TopModule (
  input clk,
  input we,
  input [2:0] addr,
  input [7:0] wdata,
  output [7:0] rdata
);

  // TODO: implement 8x8 register bank (we/addr/wdata write, async read)

endmodule
