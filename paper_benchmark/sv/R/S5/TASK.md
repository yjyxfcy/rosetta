Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: A linear feedback shift register is a shift register usually with a few XOR gates to produce the next state. A Galois LFSR shifts right, where a bit position with a 'tap' is XORed with the LSB output bit (q[0]) to produce its next value, while bit positions without a tap shift right unchanged. Build a 32-bit Galois LFSR with taps at bit positions 32, 22, 2, and 1. Reset should be active-high synchronous, and should reset q to 32'h1.

module TopModule (
  input clk,
  input reset,
  output [31:0] q
);

  // TODO: 32-bit Galois LFSR, taps at 32,22,2,1; reset to 32'h1

endmodule
