Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a decade counter that counts from 0 through 9 inclusive, with a period of 10. The reset input is active-high and synchronous, and should force the count back to 0.

Our verification flow also requires a concurrent check attached to the module: the temporal statement must be declared as a separate named assertion body and then checked by a concurrent assertion, stating that `q` must not be unknown on any rising clock edge. The delivered module must contain that named assertion body and the concurrent check that uses it.

module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
