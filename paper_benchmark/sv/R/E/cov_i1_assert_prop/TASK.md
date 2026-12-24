Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a counter whose 8-bit data output increments by 1 on every rising clock edge while rst is low, and is forced to 0 while rst is high. Drive a valid signal that is high whenever data is not 255 (0xFF).

Our verification flow also requires a concurrent check attached to the module: the temporal statement must be declared as a separate named assertion body and then checked by a concurrent assertion, stating that `data` must not be unknown on any rising clock edge. The delivered module must contain that named assertion body and the concurrent check that uses it.

module TopModule (
  input clk,
  input rst,
  output [7:0] data,
  output valid
);

  // TODO: implement incrementing counter; valid high when data != 0xFF

endmodule
