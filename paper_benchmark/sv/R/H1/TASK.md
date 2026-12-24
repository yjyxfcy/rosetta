Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build an 8-bit priority encoder. It outputs the 3-bit index of the highest-priority (most significant) set bit in `in[7:0]`, and drives `valid` high when at least one bit is set. When no bit is set, `out` should be 0 and `valid` should be 0.

module TopModule (
  input [7:0] in,
  output [2:0] out,
  output valid
);

  // TODO: drive out/valid with the index of the highest set bit in in

endmodule
