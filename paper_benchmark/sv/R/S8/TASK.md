Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: The following is the state transition table for a Moore state machine with one input, one output, and four states. Use the encoding A=2'b00, B=2'b01, C=2'b10, D=2'b11. Implement only the state transition and output logic (the combinational portion): given the current state, compute next_state and out.
  State | next in=0 | next in=1 | Output
  A     | A         | B         | 0
  B     | C         | B         | 0
  C     | A         | D         | 0
  D     | C         | B         | 1

module TopModule (
  input in,
  input [1:0] state,
  output [1:0] next_state,
  output out
);

  // TODO: implement next_state and out per the state transition table

endmodule
