Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a barrel shifter that rotates an 8-bit input right by a variable amount: out is `in` rotated right by sel[2:0] positions (bits shifted off the right end wrap to the left).

module TopModule (
  input [7:0] in,
  input [2:0] sel,
  output [7:0] out
);

  // TODO: rotate `in` right by `sel` positions

endmodule
