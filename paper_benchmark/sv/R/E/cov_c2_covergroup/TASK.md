Complete the hardware module below so that it implements the described behavior. Keep `TopModule` and every port exactly as shown, and fill in the internal logic.

Description: The following is the state transition table for a Moore state machine with one input, one output, and four states. Implement it. Include a positive-edge triggered asynchronous reset that resets the FSM to state A.
  state | next in=0 | next in=1 | output
  A     | A         | B         | 0
  B     | C         | B         | 0
  C     | A         | D         | 0
  D     | C         | B         | 1

Our verification flow also requires a functional coverage model attached to the module: a covergroup sampled on the rising clock edge that declares a named coverpoint on `out` with at least two named bins, and instantiates that covergroup. The delivered module must contain the covergroup and its instantiation.

module TopModule (
  input clk,
  input in,
  input areset,
  output out
);

  // TODO: implement the 4-state Moore FSM (async active-high reset to A)

endmodule
