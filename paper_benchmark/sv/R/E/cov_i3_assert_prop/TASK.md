Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a 4-bit up counter: on each rising edge of clk, q increments by 1 (wrapping 15->0). The rst input is active-high and synchronous, and forces q to 0.

Our verification flow also requires a concurrent check attached to the module: the temporal statement must be declared as a separate named assertion body and then checked by a concurrent assertion, stating that `q` must not be unknown on any rising clock edge. The delivered module must contain that named assertion body and the concurrent check that uses it.

module TopModule (
  input clk,
  input rst,
  output [3:0] q
);

  // TODO: implement 4-bit up counter (0..15), synchronous active-high reset

endmodule
