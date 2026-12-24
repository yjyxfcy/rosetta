Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a register bank with 8 registers of 8 bits each. On each rising edge of clk, when we is high, write wdata into the register selected by addr. rdata continuously reflects the register selected by addr.

Our coding standard also requires the zero test to be written as a reusable expression rather than inline: a named `let` declaration whose single argument is the data value `rdata` and whose body compares it against zero, together with the module-level signal that declaration drives. The delivered module must contain that let declaration and a use of it.

module TopModule (
  input clk,
  input we,
  input [2:0] addr,
  input [7:0] wdata,
  output [7:0] rdata
);

  // TODO: implement 8x8 register bank (we/addr/wdata write, async read)

endmodule
