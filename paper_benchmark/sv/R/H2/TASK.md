Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: A Gray code is a sequence where consecutive values differ in exactly one bit. Build an 8-bit Gray-code counter: q starts at 0, and on each rising edge of clk advances to the next Gray code. The reset input is active-high synchronous and forces q back to 0.

module TopModule (
  input clk,
  input reset,
  output [7:0] q
);

  // TODO: implement 8-bit Gray-code counter (sync active-high reset to 0)

endmodule
