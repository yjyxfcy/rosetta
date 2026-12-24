Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: Build a 2-to-1 mux that chooses between a and b. Choose b if both sel_b1 and sel_b2 are true; otherwise choose a. Do the same twice: once using assign statements (out_assign) and once using a procedural block (out_always).

module TopModule (
  input a,
  input b,
  input sel_b1,
  input sel_b2,
  output out_assign,
  output out_always
);

  // TODO: drive out_assign and out_always with (sel_b1 & sel_b2) ? b : a

endmodule
