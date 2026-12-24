Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a decade counter that counts from 0 through 9 inclusive, with a period of 10. The reset input is active-high and synchronous, and should force the count back to 0.

Our verification flow also requires a functional coverage model attached to the module: a covergroup sampled on the rising clock edge that declares a named coverpoint on `q` with at least two named bins, and instantiates that covergroup. The delivered module must contain the covergroup and its instantiation.

module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
