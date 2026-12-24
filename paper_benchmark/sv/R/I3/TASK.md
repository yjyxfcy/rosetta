Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a 4-bit up counter: on each rising edge of clk, q increments by 1 (wrapping 15->0). The rst input is active-high and synchronous, and forces q to 0.

module TopModule (
  input clk,
  input rst,
  output [3:0] q
);

  // TODO: implement 4-bit up counter (0..15), synchronous active-high reset

endmodule
