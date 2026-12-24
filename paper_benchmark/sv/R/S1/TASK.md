Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: A 'population count' circuit counts the number of 1s in an input vector. Build a population count circuit for a 255-bit input vector: out equals the number of 1 bits in `in`.

module TopModule (
  input [254:0] in,
  output [7:0] out
);

  // TODO: drive `out` with the number of 1 bits in `in`

endmodule
