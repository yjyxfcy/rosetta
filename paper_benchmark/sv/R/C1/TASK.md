Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a module with two parts: (1) a decade counter 0..9: q increments on each rising clock edge, wraps 9->0, and a synchronous active-high rst forces q to 0. (2) a full adder over a, b, cin producing sum and carry-out cout. Both must be driven continuously.

module TopModule (
  input clk,
  input rst,
  input a,
  input b,
  input cin,
  output [3:0] q,
  output sum,
  output cout
);

  // TODO: decade counter 0..9 (sync rst) + full adder (sum, cout)

endmodule
