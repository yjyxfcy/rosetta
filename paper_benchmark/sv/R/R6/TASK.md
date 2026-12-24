Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Make a decade counter that counts 1 through 10, inclusive. The reset input is active-high synchronous, and should reset the counter to 1.

module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (1..10), synchronous active-high reset

endmodule
