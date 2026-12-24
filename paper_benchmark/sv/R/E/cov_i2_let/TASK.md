Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a decade counter that counts from 0 through 9 inclusive, with a period of 10. The reset input is active-high and synchronous, and should force the count back to 0.

Our coding standard also requires the zero test to be written as a reusable expression rather than inline: a named `let` declaration whose single argument is the data value `q` and whose body compares it against zero, together with the module-level signal that declaration drives. The delivered module must contain that let declaration and a use of it.

module TopModule (
  input clk,
  input reset,
  output [3:0] q
);

  // TODO: implement decade counter (0..9), synchronous active-high reset

endmodule
