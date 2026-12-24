Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a counter whose 8-bit data output increments by 1 on every rising clock edge while rst is low, and is forced to 0 while rst is high. Drive a valid signal that is high whenever data is not 255 (0xFF).

Our verification flow also requires a functional coverage model attached to the module: a covergroup sampled on the rising clock edge that declares a named coverpoint on `data` with at least two named bins, and instantiates that covergroup. The delivered module must contain the covergroup and its instantiation.

module TopModule (
  input clk,
  input rst,
  output [7:0] data,
  output valid
);

  // TODO: implement incrementing counter; valid high when data != 0xFF

endmodule
