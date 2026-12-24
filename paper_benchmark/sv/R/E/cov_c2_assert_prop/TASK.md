Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: The following is the state transition table for a Moore state machine with one input, one output, and four states. Implement it. Include a positive-edge triggered asynchronous reset that resets the FSM to state A.
  state | next in=0 | next in=1 | output
  A     | A         | B         | 0
  B     | C         | B         | 0
  C     | A         | D         | 0
  D     | C         | B         | 1

Our verification flow also requires a concurrent check attached to the module: the temporal statement must be declared as a separate named assertion body and then checked by a concurrent assertion, stating that `out` must not be unknown on any rising clock edge. The delivered module must contain that named assertion body and the concurrent check that uses it.

module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore FSM (async active-high reset to A)

endmodule
