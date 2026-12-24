Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a counter whose 8-bit data output increments by 1 on every rising clock edge while rst is low, and is forced to 0 while rst is high. Drive a valid signal that is high whenever data is not 255 (0xFF).

Our coding standard also requires the zero test to be written as a reusable expression rather than inline: a named `let` declaration whose single argument is the data value `data` and whose body compares it against zero, together with the module-level signal that declaration drives. The delivered module must contain that let declaration and a use of it.

module TopModule (
  input clk,
  input rst,
  output [7:0] data,
  output valid
);

  // TODO: implement incrementing counter; valid high when data != 0xFF

endmodule
